import logging
import re
import time
import traceback
import uuid
from collections.abc import Collection
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token

logger = logging.getLogger("app.mcp")

# Details of the call in progress. Worker threads share the same dictionary.
_details: ContextVar[dict[str, Any] | None] = ContextVar("tool_call", default=None)


def note(**details: Any) -> None:
    """Add details to the current tool call's log line."""
    current = _details.get()
    if current is not None:
        current.update(details)


def note_crash(error: Exception) -> None:
    """Where an unexpected error happened, without its message."""
    frames = traceback.extract_tb(error.__traceback__)[-6:]
    note(
        error_code="INTERNAL_ERROR",
        error_type=type(error).__name__,
        # PostgreSQL error code, for database errors
        sqlstate=getattr(getattr(error, "orig", None), "sqlstate", None),
        trace=[f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames],
    )


class _SdkToolFilter(logging.Filter):
    """The SDK logs exception messages itself. Drop its lines and keep only the
    names of rejected argument fields for our line."""

    def filter(self, record: logging.LogRecord) -> bool:
        if str(record.msg).startswith("Tool %r rejected arguments"):
            args = record.args
            if isinstance(args, tuple) and len(args) == 2:
                note(error_code="INVALID_ARGUMENTS", invalid_fields=args[1])
        return False


_sdk_logger = logging.getLogger("mcp.server.mcpserver.server")
_sdk_logger.addFilter(_SdkToolFilter())
_sdk_logger.setLevel(logging.INFO)


def _safe_rpc_id(value: object) -> object:
    """The client chooses this ID, so only a short, plain one is logged."""
    if isinstance(value, int) or re.fullmatch(r"[\w-]{1,40}", str(value)):
        return value
    return None


def tool_call_logger(tool_names: Collection[str]):
    """SDK middleware that observes tools/call and changes nothing."""

    async def middleware(ctx, call_next):
        if ctx.method != "tools/call":
            return await call_next(ctx)

        name = (ctx.params or {}).get("name")
        known = name in tool_names
        token = get_access_token()
        fields: dict[str, Any] = {
            "tool": name if known else "<unknown>",  # never echo client text
            "user_id": token.subject if token else None,
            "request_id": uuid.uuid4().hex,
            "rpc_id": _safe_rpc_id(ctx.request_id),
        }
        details: dict[str, Any] = {}
        reset = _details.set(details)
        started = time.perf_counter()
        failed = True
        try:
            result = await call_next(ctx)
            failed = bool(result.get("isError"))
            return result
        except BaseException as error:
            details.setdefault("error_code", "REQUEST_FAILED")
            details.setdefault("error_type", type(error).__name__)
            raise
        finally:
            _details.reset(reset)
            fields["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)
            fields["status"] = "failure" if failed else "success"
            level = logging.INFO
            if failed:
                details.setdefault(
                    "error_code", "TOOL_ERROR" if known else "UNKNOWN_TOOL"
                )
                fields.update({k: v for k, v in details.items() if v is not None})
                crashed = details["error_code"] == "INTERNAL_ERROR"
                level = logging.ERROR if crashed else logging.WARNING
            logger.log(level, "mcp.tool_call", extra={"fields": fields})

    return middleware