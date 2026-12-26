import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.cities import UnsupportedCityError
from app.models.cart import Cart, CartItem
from app.models.catalog import Dish, Restaurant
from app.models.order import OrderConfirmation
from app.models.user import User
from app.schemas.order_preview import ConfirmationView, PreviewLine
from app.services.cart_service import CartError, check_city
from app.services.delivery_pricing import UnserviceableError, delivery_fee
from app.services.eligibility import ALLERGEN_NOTICE, block_reasons
from app.services.eta import distance_to_city_km, eta_minutes, travel_minutes
from app.services.restaurant_service import (
    RestaurantClosedError,
    RestaurantNotFoundError,
    ensure_open,
)

CONFIRMATION_LIFETIME = timedelta(minutes=5)
EXTRA_APPROVAL_ABOVE = 2000  # BR-03: exactly 2000 does not need it

_CHANGED = "The cart, a price, the delivery fee or the address changed."
_MESSAGE = "Nothing has been ordered. Placing this order needs your explicit approval."
_EXTRA_MESSAGE = (
    "Nothing has been ordered. This total is above Rs 2,000, so it needs your "
    "explicit approval and then a second one."
)


class PreviewError(Exception):
    def __init__(self, code: str, message: str, rule: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.rule = rule


@dataclass(frozen=True)
class Quote:
    """The cart priced and checked against the current data."""

    cart_id: uuid.UUID
    cart_version: int
    restaurant_id: str
    lines: list[PreviewLine]
    subtotal: int
    delivery_fee: int
    total: int  # subtotal plus delivery fee; no tax or other charge
    eta_minutes: int
    delivery_address: str
    allergen_notice: str | None
    snapshot_hash: str


def needs_extra_approval(total: int) -> bool:
    return total > EXTRA_APPROVAL_ABOVE


def snapshot_hash(
    restaurant_id: str,
    address: str,
    lines: list[PreviewLine],
    distance_km: float,
    fee: int,
) -> str:
    """Changes with a line, quantity, price, address, distance or delivery fee."""
    content = [
        restaurant_id,
        address,
        round(distance_km, 3),
        fee,
        sorted([line.dish_id, line.name, line.unit_price, line.quantity] for line in lines),
    ]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def time_status(used_at: datetime | None, expires_at: datetime, now: datetime) -> str:
    if used_at is not None:
        return "USED"
    return "EXPIRED" if now >= expires_at else "ACTIVE"


def build_quote(db: Session, user: User) -> Quote:
    """Lock the cart, recheck every rule and price it (BR-07)."""
    cart = db.scalar(
        select(Cart)
        .where(Cart.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    rows = []
    if cart is not None:
        rows = db.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(Dish.name, Dish.id)
            .execution_options(populate_existing=True)
        ).all()
    if cart is None or cart.restaurant_id is None or not rows:
        raise PreviewError("EMPTY_CART", "Your cart is empty.")

    restaurant = db.get(Restaurant, cart.restaurant_id, populate_existing=True)
    if restaurant is None:
        raise RestaurantNotFoundError("Restaurant not found")
    profile = user.profile
    check_city(profile.city, restaurant.city)
    ensure_open(restaurant)

    problems = []
    diet_problem = False
    for _, dish in rows:
        reasons = block_reasons(dish, profile.diet, profile.allergens)
        if reasons:
            diet_problem = diet_problem or any(r.code == "DIET" for r in reasons)
            problems.append(f"{dish.name}: {' '.join(r.message for r in reasons)}")
    if problems:
        raise PreviewError(
            "DISH_NOT_ALLOWED",
            "Remove these dishes first. " + " ".join(problems),
            "BR-02" if diet_problem else "BR-01",
        )

    lines = [
        PreviewLine(
            dish_id=dish.id,
            name=dish.name,
            unit_price=dish.price,
            quantity=item.quantity,
            line_total=dish.price * item.quantity,
        )
        for item, dish in rows
    ]
    settings = get_settings()
    distance = distance_to_city_km(restaurant.city, restaurant.lat, restaurant.lng)
    fee = delivery_fee(distance, settings.delivery_fee_bands)  # may be unserviceable
    travel = travel_minutes(
        restaurant.city,
        restaurant.lat,
        restaurant.lng,
        settings.travel_speed_kmph,
    )
    subtotal = sum(line.line_total for line in lines)
    return Quote(
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        lines=lines,
        subtotal=subtotal,
        delivery_fee=fee,
        total=subtotal + fee,
        eta_minutes=eta_minutes((dish.prep_minutes for _, dish in rows), travel),
        delivery_address=profile.address,
        allergen_notice=ALLERGEN_NOTICE if profile.allergens else None,
        snapshot_hash=snapshot_hash(
            restaurant.id, profile.address, lines, distance, fee
        ),
    )


def create_preview(db: Session, user: User, max_total: int | None) -> ConfirmationView:
    quote = build_quote(db, user)
    budget = max_total if max_total is not None else user.profile.default_budget
    now = datetime.now(timezone.utc)
    confirmation = OrderConfirmation(
        id=uuid.uuid4(),
        user_id=user.id,
        cart_id=quote.cart_id,
        restaurant_id=quote.restaurant_id,
        cart_version=quote.cart_version,
        snapshot_hash=quote.snapshot_hash,
        delivery_fee=quote.delivery_fee,
        total=quote.total,
        budget_limit=budget,
        over_budget=quote.total > budget,
        requires_extra_approval=needs_extra_approval(quote.total),
        created_at=now,
        expires_at=now + CONFIRMATION_LIFETIME,
    )
    db.add(confirmation)
    view = _view(confirmation, "ACTIVE", None, quote)
    db.commit()
    return view


def get_confirmation(db: Session, user: User, confirmation_id: uuid.UUID) -> ConfirmationView:
    confirmation = _owned(db, user, confirmation_id)
    status, reason, quote = _evaluate(db, user, confirmation)
    return _view(confirmation, status, reason, quote)


def ensure_usable(
    db: Session, user: User, confirmation_id: uuid.UUID
) -> tuple[OrderConfirmation, Quote]:
    """For order placement: return the confirmation only if it can still be used.

    A broken rule (closed, city, diet, allergen, unserviceable) raises its own
    error. Placement must set used_at in the same transaction as the order.
    """
    confirmation = _owned(db, user, confirmation_id)
    status = time_status(
        confirmation.used_at, confirmation.expires_at, datetime.now(timezone.utc)
    )
    if status == "USED":
        raise PreviewError("CONFIRMATION_REUSED", "This confirmation was already used.", "BR-06")
    if status == "EXPIRED":
        raise PreviewError(
            "CONFIRMATION_INVALID", "This confirmation expired. Preview again.", "BR-05"
        )
    quote = build_quote(db, user)
    if not _matches(quote, confirmation):
        raise PreviewError("CONFIRMATION_INVALID", f"{_CHANGED} Preview again.", "BR-05")
    return confirmation, quote


def _matches(quote: Quote, confirmation: OrderConfirmation) -> bool:
    return (
        quote.cart_id == confirmation.cart_id
        and quote.cart_version == confirmation.cart_version
        and quote.snapshot_hash == confirmation.snapshot_hash
        and quote.delivery_fee == confirmation.delivery_fee
        and quote.total == confirmation.total
    )


def _owned(db: Session, user: User, confirmation_id: uuid.UUID) -> OrderConfirmation:
    """Another user's confirmation looks exactly like a missing one."""
    confirmation = db.scalar(
        select(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user.id,
        )
        .execution_options(populate_existing=True)
    )
    if confirmation is None:
        raise PreviewError("CONFIRMATION_NOT_FOUND", "Confirmation not found", "BR-05")
    return confirmation


def _evaluate(
    db: Session, user: User, confirmation: OrderConfirmation
) -> tuple[str, str | None, Quote | None]:
    """Status, reason, and the current quote (only when ACTIVE)."""
    status = time_status(
        confirmation.used_at, confirmation.expires_at, datetime.now(timezone.utc)
    )
    if status == "USED":
        return status, "This confirmation was already used.", None
    if status == "EXPIRED":
        return status, "This confirmation expired. Preview again.", None
    try:
        quote = build_quote(db, user)
    except (
        PreviewError,
        CartError,
        RestaurantClosedError,
        RestaurantNotFoundError,
        UnsupportedCityError,
        UnserviceableError,
    ) as error:
        return "OUTDATED", f"{error} Preview again.", None
    if not _matches(quote, confirmation):
        return "OUTDATED", f"{_CHANGED} Preview again.", None
    return "ACTIVE", None, quote


def _view(
    confirmation: OrderConfirmation,
    status: str,
    reason: str | None,
    quote: Quote | None,
) -> ConfirmationView:
    if quote is None:
        message = "Nothing has been ordered with this confirmation."
        if status == "USED":
            message = "This confirmation has already been used for an order."
    else:
        message = _EXTRA_MESSAGE if confirmation.requires_extra_approval else _MESSAGE
    return ConfirmationView(
        confirmation_id=confirmation.id,
        status=status,  # type: ignore[arg-type]
        status_reason=reason,
        restaurant_id=confirmation.restaurant_id,
        delivery_fee=confirmation.delivery_fee,
        total=confirmation.total,
        budget_limit=confirmation.budget_limit,
        over_budget=confirmation.over_budget,
        requires_extra_approval=confirmation.requires_extra_approval,
        expires_at=confirmation.expires_at,
        items=quote.lines if quote else None,
        subtotal=quote.subtotal if quote else None,
        eta_minutes=quote.eta_minutes if quote else None,
        delivery_address=quote.delivery_address if quote else None,
        allergen_notice=quote.allergen_notice if quote else None,
        message=message,
    )