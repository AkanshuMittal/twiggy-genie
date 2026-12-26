"""Turn expected service errors into safe tool errors.

Anything not listed here is left alone: the SDK then reports only
"Error executing tool <name>", with no internal details.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver.exceptions import ToolError

from app.core.cities import UnsupportedCityError
from app.mcp_server.tool_log import note, note_crash
from app.services.cart_service import CartError
from app.services.delivery_pricing import UnserviceableError
from app.services.order_service import OrderError
from app.services.preview_service import PreviewError
from app.services.restaurant_service import (
    RestaurantClosedError,
    RestaurantNotFoundError,
)


def _error(code: str, message: str, rule: str | None = None, **extra: str) -> ToolError:
    note(error_code=code, rule=rule)  # for the log line
    return ToolError(
        json.dumps({"code": code, "message": message, "rule": rule, **extra})
    )


@contextmanager
def safe_errors() -> Iterator[None]:
    try:
        yield
    except OrderError as e:
        extra = {"order_id": str(e.order_id)} if e.order_id else {}
        raise _error(e.code, e.message, e.rule, **extra) from None
    except (PreviewError, CartError) as e:
        raise _error(e.code, e.message, e.rule) from None
    except RestaurantClosedError as e:
        raise _error("RESTAURANT_CLOSED", str(e), "BR-08") from None
    except RestaurantNotFoundError as e:
        raise _error("RESTAURANT_NOT_FOUND", str(e)) from None
    except UnserviceableError as e:
        raise _error("RESTAURANT_UNSERVICEABLE", str(e)) from None
    except UnsupportedCityError as e:
        raise _error("UNSUPPORTED_CITY", str(e)) from None
    except ToolError:
        note(error_code="NOT_AUTHENTICATED")
        raise
    except Exception as e:
        note_crash(e)
        raise  # the SDK still hides the details from the client