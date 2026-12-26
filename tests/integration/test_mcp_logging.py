import json
import logging

import pytest

from app.core.logs import JsonFormatter
from app.core.security import decode_access_token
from app.services import cart_service
from tests.integration.test_mcp_server import _call, _rpc, _token
from tests.integration.test_order_preview_api import shop  # noqa: F401 (fixture)


@pytest.fixture
def logs(caplog):
    # Migration tests can leave existing loggers disabled.
    logging.getLogger("app.mcp").disabled = False
    logging.getLogger("mcp.server.mcpserver.server").disabled = False
    caplog.set_level(logging.INFO)
    return caplog


def _lines(logs, event="mcp.tool_call") -> list[dict]:
    formatter = JsonFormatter()
    return [
        json.loads(formatter.format(record))
        for record in logs.records
        if record.name == "app.mcp" and record.getMessage() == event
    ]


def test_a_successful_call_is_logged(client, logs):
    token = _token(client)
    _call(client, token, "view_cart")

    (line,) = _lines(logs)
    assert (line["level"], line["tool"], line["status"]) == ("INFO", "view_cart", "success")
    assert line["user_id"] == str(decode_access_token(token))
    assert line["request_id"] and line["rpc_id"] == 1
    assert line["duration_ms"] >= 0
    assert "error_code" not in line


def test_a_refused_call_logs_code_and_rule(client, shop, logs):  # noqa: F811
    token = _token(client, allergens=["dairy"])
    _call(client, token, "add_to_cart", dish_id=shop["paneer"], quantity=1)

    (line,) = _lines(logs)
    assert (line["level"], line["status"]) == ("WARNING", "failure")
    assert (line["error_code"], line["rule"]) == ("DISH_NOT_ALLOWED", "BR-01")
    assert "dairy" not in json.dumps(line)  # no profile data


def test_invalid_arguments_log_field_names_not_values(client, logs):
    _call(client, _token(client), "add_to_cart", dish_id="D1", quantity=98765)

    (line,) = _lines(logs)
    assert (line["status"], line["error_code"]) == ("failure", "INVALID_ARGUMENTS")
    assert line["invalid_fields"] == ["quantity"]
    assert "98765" not in logs.text


def test_an_unknown_tool_name_is_not_echoed(client, logs):
    _rpc(client, _token(client), "tools/call", {"name": "my-secret-text", "arguments": {}})

    (line,) = _lines(logs)
    assert (line["tool"], line["status"]) == ("<unknown>", "failure")
    assert "my-secret-text" not in json.dumps(line)


def test_a_crash_is_logged_without_secrets(client, logs, monkeypatch):
    token = _token(client)

    def broken(db, user):
        raise RuntimeError("postgresql://admin:hunter2@db-host/prod")

    monkeypatch.setattr(cart_service, "view_cart", broken)
    _call(client, token, "view_cart")

    (line,) = _lines(logs)
    assert (line["level"], line["status"]) == ("ERROR", "failure")
    assert (line["error_code"], line["error_type"]) == ("INTERNAL_ERROR", "RuntimeError")
    assert any("broken" in frame for frame in line["trace"])
    everything = logs.text + json.dumps(line)
    assert "hunter2" not in everything and token not in everything


def test_a_rejected_token_is_logged_without_the_token(client, logs):
    assert _rpc(client, "not-a-real-token", "tools/list").status_code == 401

    (line,) = _lines(logs, "mcp.auth_rejected")
    assert line["reason"] == "invalid_or_expired_token"
    assert "not-a-real-token" not in logs.text


def test_listing_tools_is_not_a_tool_call(client, logs):
    _rpc(client, _token(client), "tools/list")
    assert _lines(logs) == []