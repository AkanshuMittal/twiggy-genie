"""/mcp end to end: evaluator token -> Bearer auth -> tool -> service -> database."""

import json
import uuid

import pytest

from app.core.security import create_access_token, decode_access_token
from app.models import User
from app.services import cart_service
from tests.integration.test_order_preview_api import shop  # noqa: F401 (fixture)

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _token(client, **profile) -> str:
    body = {"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500, **profile}
    response = client.post("/api/eval/token", json=body)
    assert response.status_code == 200, response.text
    return response.json()["token"]


def _rpc(client, token, method, params=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=headers)


def _call(client, token, tool, **arguments) -> dict:
    response = _rpc(client, token, "tools/call", {"name": tool, "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["result"]


def _ok(client, token, tool, **arguments):
    result = _call(client, token, tool, **arguments)
    assert not result["isError"], result["content"]
    return result["structuredContent"]


def _refused(client, token, tool, **arguments) -> dict:
    """The typed error of a refused call: code, message, rule."""
    result = _call(client, token, tool, **arguments)
    assert result["isError"]
    text = result["content"][0]["text"]
    return json.loads(text[text.index("{") :])


def _order(client, token, dish_id, quantity=1) -> dict:
    _ok(client, token, "add_to_cart", dish_id=dish_id, quantity=quantity)
    preview = _ok(client, token, "preview_order")
    return _ok(client, token, "place_order", confirmation_id=preview["confirmation_id"])


def test_initialize_and_exactly_eight_tools(client):
    token = _token(client)
    start = _rpc(
        client,
        token,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    )
    assert start.status_code == 200, start.text

    tools = _rpc(client, token, "tools/list").json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == TOOLS and len(tools) == 8
    for tool in tools:
        assert tool["description"] and tool["inputSchema"] and tool["outputSchema"]
        assert "user_id" not in tool["inputSchema"].get("properties", {})


def test_input_schemas(client):
    tools = _rpc(client, _token(client), "tools/list").json()["result"]["tools"]
    schemas = {tool["name"]: tool["inputSchema"] for tool in tools}
    required = {name: set(schema.get("required", [])) for name, schema in schemas.items()}
    assert required == {
        "search_restaurants": set(),
        "get_menu": {"restaurant_id"},
        "add_to_cart": {"dish_id", "quantity"},
        "view_cart": set(),
        "preview_order": set(),
        "place_order": {"confirmation_id"},
        "track_order": {"order_id"},
        "cancel_order": {"order_id"},
    }
    quantity = schemas["add_to_cart"]["properties"]["quantity"]
    assert (quantity["minimum"], quantity["maximum"]) == (0, 100)


def test_missing_and_bad_tokens_get_401(client, session_factory):
    good = _token(client)
    inactive = _token(client)
    with session_factory() as db:
        db.get(User, decode_access_token(inactive)).is_active = False
        db.commit()
    unknown_user = create_access_token(uuid.uuid4())
    for token in (None, "", "rubbish", good[:-2] + "xx", inactive, unknown_user):
        assert _rpc(client, token, "tools/list").status_code == 401, token
    assert _rpc(client, good, "tools/list").status_code == 200


def test_unknown_host_is_refused(client):
    response = client.post("/mcp", json={}, headers={"Host": "evil.example"})
    assert response.status_code in (401, 421)


def test_full_ordering_flow_with_an_evaluator_token(client, shop):  # noqa: F811
    token = _token(client, budget=1000)

    found = _ok(client, token, "search_restaurants", cuisine="Test")["result"]
    assert shop["restaurant"] in [r["restaurant_id"] for r in found]
    menu = _ok(client, token, "get_menu", restaurant_id=shop["restaurant"])
    assert {d["dish_id"] for d in menu["dishes"]} == {shop["paneer"], shop["naan"]}
    _ok(client, token, "add_to_cart", dish_id=shop["paneer"], quantity=2)
    cart = _ok(client, token, "add_to_cart", dish_id=shop["naan"], quantity=1)
    assert cart["subtotal"] == 440
    cart = _ok(client, token, "add_to_cart", dish_id=shop["naan"], quantity=0)
    assert cart["subtotal"] == 400
    assert _ok(client, token, "view_cart") == cart

    preview = _ok(client, token, "preview_order", max_total=1000)
    assert (preview["total"], preview["over_budget"]) == (420, False)
    assert "Evaluator placeholder address" in preview["delivery_address"]

    arguments = {
        "confirmation_id": preview["confirmation_id"],
        "idempotency_key": "mcp-1",
    }
    order = _ok(client, token, "place_order", **arguments)
    assert (order["status"], order["total"]) == ("PLACED", 420)
    assert _ok(client, token, "place_order", **arguments) == order  # safe retry
    reused = _refused(client, token, "place_order", confirmation_id=preview["confirmation_id"])
    assert reused["code"] == "CONFIRMATION_REUSED"

    tracked = _ok(client, token, "track_order", order_id=order["order_id"])
    assert tracked == order


def test_cancel_an_eligible_order(client, shop):  # noqa: F811
    token = _token(client)
    order = _order(client, token, shop["paneer"])
    cancelled = _ok(client, token, "cancel_order", order_id=order["order_id"])
    assert cancelled["status"] == "CANCELLED"
    again = _refused(client, token, "cancel_order", order_id=order["order_id"])
    assert again["code"] == "ORDER_ALREADY_CANCELLED"


def test_users_cannot_reach_each_other(client, shop):  # noqa: F811
    first, second = _token(client), _token(client)
    order = _order(client, first, shop["paneer"])
    _ok(client, first, "add_to_cart", dish_id=shop["naan"], quantity=1)
    confirmation = _ok(client, first, "preview_order")["confirmation_id"]

    assert _ok(client, second, "view_cart")["items"] == []
    for tool in ("track_order", "cancel_order"):
        error = _refused(client, second, tool, order_id=order["order_id"])
        assert error["code"] == "ORDER_NOT_FOUND"
    error = _refused(client, second, "place_order", confirmation_id=confirmation)
    assert error["code"] == "CONFIRMATION_INVALID"

    # an extra user_id argument changes nothing
    mine = _ok(client, first, "view_cart", user_id=str(decode_access_token(second)))
    assert [line["dish_id"] for line in mine["items"]] == [shop["naan"]]


def test_high_value_needs_acknowledgement(client, shop):  # noqa: F811
    token = _token(client, budget=5000)
    _ok(client, token, "add_to_cart", dish_id=shop["paneer"], quantity=11)
    preview = _ok(client, token, "preview_order")
    assert preview["requires_extra_approval"] is True
    confirmation = preview["confirmation_id"]
    error = _refused(client, token, "place_order", confirmation_id=confirmation)
    assert error["code"] == "HIGH_VALUE_APPROVAL_REQUIRED"
    order = _ok(
        client,
        token,
        "place_order",
        confirmation_id=confirmation,
        acknowledge_high_value=True,
    )
    assert order["total"] == 2220


@pytest.mark.parametrize(
    ("profile", "rule"), [({"allergens": ["dairy"]}, "BR-01"), ({"diet": "jain"}, "BR-02")]
)
def test_allergen_and_diet_guardrails(client, shop, profile, rule):  # noqa: F811
    token = _token(client, **profile)
    error = _refused(client, token, "add_to_cart", dish_id=shop["paneer"], quantity=1)
    assert (error["code"], error["rule"]) == ("DISH_NOT_ALLOWED", rule)


def test_typed_errors_and_invented_ids(client):
    token = _token(client)
    error = _refused(client, token, "get_menu", restaurant_id="R-none")
    assert error["code"] == "RESTAURANT_NOT_FOUND"
    error = _refused(client, token, "place_order", confirmation_id=str(uuid.uuid4()))
    assert error["code"] == "CONFIRMATION_INVALID"
    assert _refused(client, token, "preview_order")["code"] == "EMPTY_CART"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("add_to_cart", {"dish_id": "D1", "quantity": -1}),
        ("add_to_cart", {"dish_id": "D1", "quantity": "2"}),
        ("get_menu", {"restaurant_id": "../etc"}),
        ("preview_order", {"max_total": 0}),
        ("place_order", {"confirmation_id": "yes"}),
        ("place_order", {"confirmation_id": str(uuid.uuid4()), "acknowledge_high_value": "true"}),
        ("search_restaurants", {"min_rating": 9}),
    ],
)
def test_invalid_arguments_are_errors(client, tool, arguments):
    assert _call(client, _token(client), tool, **arguments)["isError"]


def test_internal_errors_are_hidden(client, monkeypatch):
    token = _token(client)

    def broken(db, user):
        raise RuntimeError("postgresql://admin:hunter2@db-host/prod")

    monkeypatch.setattr(cart_service, "view_cart", broken)
    result = _call(client, token, "view_cart")
    assert result["isError"]
    assert "hunter2" not in json.dumps(result) and "postgresql" not in json.dumps(result)


def test_the_server_can_start_again(client):
    """The `client` fixture already started the app once per test; do it twice here."""
    from fastapi.testclient import TestClient

    from app.main import app

    token = _token(client)
    for _ in range(2):
        with TestClient(app) as again:
            assert _rpc(again, token, "tools/list").status_code == 200