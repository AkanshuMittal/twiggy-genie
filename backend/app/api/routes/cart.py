import uuid
from collections.abc import Callable

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, DbSession
from app.core.cities import UnsupportedCityError
from app.schemas.cart import AddCartItem, CartView, UpdateCartItem
from app.services import cart_service
from app.services.restaurant_service import (
    RestaurantClosedError,
    RestaurantNotFoundError,
)

router = APIRouter(prefix="/api/cart", tags=["cart"])


def _error(status_code: int, code: str, message: str, rule: str | None) -> HTTPException:
    detail = {"code": code, "message": message, "rule": rule}
    return HTTPException(status_code=status_code, detail=detail)


def _run(action: Callable[[], CartView]) -> CartView:
    """Turn service errors into HTTP errors."""
    try:
        return action()
    except (cart_service.DishNotFoundError, cart_service.CartItemNotFoundError) as e:
         raise _error(404, e.code, e.message, e.rule) from None
    except cart_service.DishNotAllowedError as e:
        raise _error(422, e.code, e.message, e.rule) from None
    except cart_service.CartError as e:
        raise _error(409, e.code, e.message, e.rule) from None
    except RestaurantNotFoundError as e:
        raise _error(404, "RESTAURANT_NOT_FOUND", str(e), None) from None
    except RestaurantClosedError as e:
        raise _error(409, "RESTAURANT_CLOSED", str(e), "BR-08") from None
    except UnsupportedCityError as e:
        raise _error(422, "UNSUPPORTED_CITY", str(e), None) from None



@router.get("", response_model=CartView)
def view_cart(current_user: CurrentUser, db: DbSession) -> CartView:
    return _run(lambda: cart_service.view_cart(db, current_user))


@router.post("/items", response_model=CartView)
def add_item(payload: AddCartItem, current_user: CurrentUser, db: DbSession) -> CartView:
    return _run(
        lambda: cart_service.set_quantity(
            db, current_user, payload.dish_id, payload.quantity
        )
    )


@router.patch("/items/{item_id}", response_model=CartView)
def update_item(
    item_id: uuid.UUID,
    payload: UpdateCartItem,
    current_user: CurrentUser,
    db: DbSession,
) -> CartView:
    return _run(
        lambda: cart_service.update_item(db, current_user, item_id, payload.quantity)
    )


@router.delete("/items/{item_id}", response_model=CartView)
def remove_item(
    item_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> CartView:
    return _run(lambda: cart_service.remove_item(db, current_user, item_id))


@router.delete("", response_model=CartView)
def clear_cart(current_user: CurrentUser, db: DbSession) -> CartView:
    return _run(lambda: cart_service.clear_cart(db, current_user))