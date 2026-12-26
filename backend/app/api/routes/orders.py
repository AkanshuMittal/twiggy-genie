import uuid
from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, HTTPException, Response

from app.api.deps import CurrentUser, DbSession
from app.core.cities import UnsupportedCityError
from app.schemas.order_placement import OrderView, PlaceOrderRequest
from app.schemas.order_preview import ConfirmationView, PreviewRequest
from app.services import order_service, preview_service
from app.services.cart_service import CartError
from app.services.delivery_pricing import UnserviceableError
from app.services.restaurant_service import (
    RestaurantClosedError,
    RestaurantNotFoundError,
)

T = TypeVar("T")

router = APIRouter(prefix="/api/orders", tags=["orders"])

_STATUS = {
    "CONFIRMATION_NOT_FOUND": 404,
    "ORDER_NOT_FOUND": 404,
    "DISH_NOT_ALLOWED": 422,
}


def _error(
    status_code: int, code: str, message: str, rule: str | None, **extra: str
) -> HTTPException:
    detail = {"code": code, "message": message, "rule": rule, **extra}
    return HTTPException(status_code=status_code, detail=detail)


def _run(action: Callable[[], T]) -> T:
    """Turn service errors into HTTP errors."""
    try:
        return action()
    except order_service.OrderError as e:
        extra = {"order_id": str(e.order_id)} if e.order_id else {}
        status_code = _STATUS.get(e.code, 409)
        raise _error(status_code, e.code, e.message, e.rule, **extra) from None
    except preview_service.PreviewError as e:
        raise _error(_STATUS.get(e.code, 409), e.code, e.message, e.rule) from None
    except CartError as e:
        raise _error(409, e.code, e.message, e.rule) from None
    except UnserviceableError as e:
        raise _error(422, "RESTAURANT_UNSERVICEABLE", str(e), None) from None
    except RestaurantClosedError as e:
        raise _error(409, "RESTAURANT_CLOSED", str(e), "BR-08") from None
    except RestaurantNotFoundError as e:
        raise _error(404, "RESTAURANT_NOT_FOUND", str(e), None) from None
    except UnsupportedCityError as e:
        raise _error(422, "UNSUPPORTED_CITY", str(e), None) from None


@router.post("/preview", response_model=ConfirmationView, status_code=201)
def preview_order(
    current_user: CurrentUser, db: DbSession, payload: PreviewRequest | None = None
) -> ConfirmationView:
    max_total = payload.max_total if payload else None
    return _run(lambda: preview_service.create_preview(db, current_user, max_total))


@router.get("/confirmations/{confirmation_id}", response_model=ConfirmationView)
def get_confirmation(
    confirmation_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> ConfirmationView:
    return _run(
        lambda: preview_service.get_confirmation(db, current_user, confirmation_id)
    )


@router.post("", response_model=OrderView, status_code=201)
def place_order(
    payload: PlaceOrderRequest,
    current_user: CurrentUser,
    db: DbSession,
    response: Response,
) -> OrderView:
    """201 for a new order. 200 when a retry returns the existing one."""
    order, created = _run(
        lambda: order_service.place_order(db, current_user, payload)
    )
    if not created:
        response.status_code = 200
    return order


@router.get("/{order_id}", response_model=OrderView)
def track_order(
    order_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> OrderView:
    return _run(lambda: order_service.get_order(db, current_user, order_id))


@router.post("/{order_id}/cancel", response_model=OrderView)
def cancel_order(
    order_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> OrderView:
    return _run(lambda: order_service.cancel_order(db, current_user, order_id))