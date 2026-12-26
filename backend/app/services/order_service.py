import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.cart import Cart
from app.models.order import Order, OrderConfirmation, OrderItem
from app.models.user import User
from app.schemas.order_placement import OrderView, PlaceOrderRequest
from app.schemas.order_preview import PreviewLine
from app.services import preview_service
from app.services.cart_service import empty_cart
from app.services.order_lifecycle import OrderStatus, can_cancel, derive_status
from app.services.preview_service import PreviewError, Quote


class OrderError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        rule: str | None = None,
        order_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.rule = rule
        self.order_id = order_id


def place_order(
    db: Session, user: User, request: PlaceOrderRequest
) -> tuple[OrderView, bool]:
    """Return the order and whether this call created it.

    Everything happens in one transaction. Any error undoes all of it.
    """
    try:
        try:
            return _place(db, user, request)
        except IntegrityError:
            # A unique index stopped a duplicate. Look again: the order exists now.
            db.rollback()
            return _place(db, user, request)
    except Exception:
        db.rollback()
        raise


def get_order(db: Session, user: User, order_id: uuid.UUID) -> OrderView:
    """Track an order. Reads only; the status is calculated, not stored."""
    return _view(db, _owned_order(db, user.id, order_id))


def cancel_order(db: Session, user: User, order_id: uuid.UUID) -> OrderView:
    """Allowed only while PLACED or ACCEPTED (BR-09)."""
    try:
        # The lock makes a second cancel wait and then see cancelled_at.
        order = _owned_order(db, user.id, order_id, lock=True)
        now = _database_time(db)  # read after any wait for the lock
        status = _status(order, now)
        if status is OrderStatus.CANCELLED:
            raise OrderError(
                "ORDER_ALREADY_CANCELLED", "This order is already cancelled.", "BR-09"
            )
        if not can_cancel(status):
            raise OrderError(
                "CANCELLATION_NOT_ALLOWED",
                f"This order is {status.value}. It can be cancelled only while "
                "PLACED or ACCEPTED.",
                "BR-09",
            )
        order.cancelled_at = now
        db.flush()
        view = _view(db, order)
        db.commit()
        return view
    except Exception:
        db.rollback()  # releases the lock
        raise


def _owned_order(
    db: Session, user_id: uuid.UUID, order_id: uuid.UUID, lock: bool = False
) -> Order:
    """Another user's order looks exactly like a missing one."""
    query = (
        select(Order)
        .where(Order.id == order_id, Order.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    order = db.scalar(query)
    if order is None:
        raise OrderError("ORDER_NOT_FOUND", "Order not found")
    return order


def _database_time(db: Session) -> datetime:
    """The database's current time, not the time the transaction started."""
    now = db.scalar(select(func.clock_timestamp()))
    assert now is not None
    return now


def _status(order: Order, now: datetime) -> OrderStatus:
    return derive_status(
        order.placed_at, order.cancelled_at, now, get_settings().order_step_seconds
    )


def _place(
    db: Session, user: User, request: PlaceOrderRequest
) -> tuple[OrderView, bool]:
    # One order at a time per user: a second request waits here.
    cart = db.scalar(
        select(Cart)
        .where(Cart.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    # A retry comes first: it must work after expiry and after the cart is emptied.
    key = request.idempotency_key
    if key is not None:
        existing = _find(db, user.id, Order.idempotency_key == key)
        if existing is not None:
            if existing.confirmation_id != request.confirmation_id:
                raise OrderError(
                    "IDEMPOTENCY_KEY_CONFLICT",
                    "This key was already used for a different order.",
                    "EC-08",
                )
            view = _view(db, existing)
            db.commit()  # nothing changed; this releases the lock
            return view, False

    try:
        confirmation, quote = preview_service.ensure_usable(
            db, user, request.confirmation_id
        )
    except PreviewError as error:
        if error.code == "CONFIRMATION_NOT_FOUND":
            raise OrderError(
                "CONFIRMATION_INVALID", "This confirmation is not valid.", "BR-05"
            ) from None
        if error.code == "CONFIRMATION_REUSED":
            used = _find(db, user.id, Order.confirmation_id == request.confirmation_id)
            raise OrderError(
                error.code, error.message, "BR-06", used.id if used else None
            ) from None
        raise

    if confirmation.requires_extra_approval and not request.acknowledge_high_value:
        raise OrderError(
            "HIGH_VALUE_APPROVAL_REQUIRED",
            f"The total is Rs {confirmation.total}, above Rs 2,000. Ask the user "
            "again, then send acknowledge_high_value: true.",
            "BR-03",
        )

    if cart is None:  # ensure_usable already refused an empty cart
        raise OrderError("CONFIRMATION_INVALID", "Preview again.", "BR-05")
    order = _create(db, user, confirmation, quote, key)
    confirmation.used_at = datetime.now(timezone.utc)
    empty_cart(db, cart)
    db.flush()
    view = _view(db, order)
    db.commit()
    return view, True


def _create(
    db: Session,
    user: User,
    confirmation: OrderConfirmation,
    quote: Quote,
    key: str | None,
) -> Order:
    """Copy the verified quote. Names and prices are kept as they were."""
    order = Order(
        id=uuid.uuid4(),
        user_id=user.id,
        restaurant_id=quote.restaurant_id,
        confirmation_id=confirmation.id,
        idempotency_key=key,
        total=quote.total,
        delivery_address=quote.delivery_address,
        eta_minutes=quote.eta_minutes,
        items=[
            OrderItem(
                restaurant_id=quote.restaurant_id,
                dish_id=line.dish_id,
                dish_name=line.name,
                unit_price=line.unit_price,
                quantity=line.quantity,
            )
            for line in quote.lines
        ],
    )
    db.add(order)
    db.flush()
    db.refresh(order, ["placed_at"])  # set by the database clock
    return order


def _find(db: Session, user_id: uuid.UUID, condition) -> Order | None:
    """Only the caller's own orders are ever searched."""
    return db.scalar(select(Order).where(Order.user_id == user_id, condition))


def _view(db: Session, order: Order) -> OrderView:
    lines = [
        PreviewLine(
            dish_id=item.dish_id,
            name=item.dish_name,
            unit_price=item.unit_price,
            quantity=item.quantity,
            line_total=item.unit_price * item.quantity,
        )
        for item in sorted(order.items, key=lambda item: (item.dish_name, item.dish_id))
    ]
    status = _status(order, _database_time(db))
    fee = order.confirmation.delivery_fee
    return OrderView(
        order_id=order.id,
        status=status.value,
        restaurant_id=order.restaurant_id,
        items=lines,
        subtotal=order.total - fee,
        delivery_fee=fee,
        total=order.total,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
    )