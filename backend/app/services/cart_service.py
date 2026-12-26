import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.cities import UnsupportedCityError, canonical_city
from app.models.cart import Cart, CartItem
from app.models.catalog import Dish, Restaurant
from app.models.user import User
from app.schemas.cart import MAX_QUANTITY, CartLine, CartView
from app.services.eligibility import ALLERGEN_NOTICE, block_reasons
from app.services.restaurant_service import RestaurantNotFoundError, ensure_open


class CartError(Exception):
    """A refused cart change. `code` and `rule` are safe to show to a client."""

    def __init__(self, code: str, message: str, rule: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.rule = rule


class DishNotFoundError(CartError):
    def __init__(self) -> None:
        super().__init__("DISH_NOT_FOUND", "Dish not found")


class CartItemNotFoundError(CartError):
    def __init__(self) -> None:
        super().__init__("CART_ITEM_NOT_FOUND", "Cart item not found")


class DishNotAllowedError(CartError):
    pass


def check_city(profile_city: str, restaurant_city: str) -> None:
    """The restaurant must be in the user's city. Restaurant cities are canonical.

    Order preview must call this again: the profile can change after adding.
    """
    if canonical_city(profile_city) != restaurant_city:
        raise CartError(
            "CITY_MISMATCH",
            f"This restaurant is in {restaurant_city}, not in your profile's city.",
        )


def view_cart(db: Session, user: User) -> CartView:
    """Reading never creates a cart."""
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None or cart.restaurant_id is None:
        return _empty_view()
    rows = db.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart.id)
        .order_by(Dish.name, Dish.id)
    ).all()
    if not rows:
        return _empty_view()

    restaurant = _restaurant(db, cart.restaurant_id)
    profile = user.profile
    lines = []
    for item, dish in rows:
        messages = [
            r.message for r in block_reasons(dish, profile.diet, profile.allergens)
        ]
        if not restaurant.is_open:
            messages.insert(0, "The restaurant is closed.")
        try:
            check_city(profile.city, restaurant.city)
        except (CartError, UnsupportedCityError) as error:
            messages.insert(0, str(error))
        lines.append(
            CartLine(
                item_id=item.id,
                dish_id=dish.id,
                name=dish.name,
                unit_price=dish.price,
                quantity=item.quantity,
                line_total=dish.price * item.quantity,
                allowed=not messages,
                blocked_reason=" ".join(messages) or None,
            )
        )
    return CartView(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=lines,
        subtotal=sum(line.line_total for line in lines),
        allergen_notice=ALLERGEN_NOTICE if profile.allergens else None,
    )


def set_quantity(db: Session, user: User, dish_id: str, quantity: int) -> CartView:
    """Set the amount of a dish. 0 removes it and skips all eligibility checks."""
    if not 0 <= quantity <= MAX_QUANTITY:
        raise CartError(
            "INVALID_QUANTITY", f"Quantity must be from 0 to {MAX_QUANTITY}."
        )
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise DishNotFoundError

    cart = _locked_cart(db, user.id, create=quantity > 0)
    item = None
    if cart is not None:
        item = db.scalar(
            select(CartItem).where(
                CartItem.cart_id == cart.id, CartItem.dish_id == dish.id
            )
        )

    if quantity == 0:
        if cart is not None and item is not None:
            _remove(db, cart, item)
    else:
        _check_orderable(db, user, dish)
        if cart is None:  # it was just created, so this should never happen
            raise CartError("CART_UNAVAILABLE", "Your cart could not be created.")
        if cart.restaurant_id not in (None, dish.restaurant_id):
            raise CartError(
                "DIFFERENT_RESTAURANT",
                "Your cart has dishes from another restaurant. Clear the cart first.",
                "BR-10",
            )
        if item is None:
            cart.restaurant_id = dish.restaurant_id
            cart.version += 1
            db.flush()  # the cart must name the restaurant before the line exists
            db.add(
                CartItem(
                    cart_id=cart.id,
                    restaurant_id=dish.restaurant_id,
                    dish_id=dish.id,
                    quantity=quantity,
                )
            )
        elif item.quantity != quantity:
            item.quantity = quantity
            cart.version += 1

    db.commit()
    return view_cart(db, user)


def update_item(db: Session, user: User, item_id: uuid.UUID, quantity: int) -> CartView:
    if quantity < 1:
        raise CartError("INVALID_QUANTITY", "Quantity must be at least 1.")
    _, item = _owned_item(db, user.id, item_id)
    return set_quantity(db, user, item.dish_id, quantity)


def remove_item(db: Session, user: User, item_id: uuid.UUID) -> CartView:
    cart, item = _owned_item(db, user.id, item_id)
    _remove(db, cart, item)
    db.commit()
    return view_cart(db, user)


def clear_cart(db: Session, user: User) -> CartView:
    """Delete the lines. The cart row stays: earlier confirmations refer to it."""
    cart = _locked_cart(db, user.id, create=False)
    if cart is not None:
        empty_cart(db, cart)
    db.commit()
    return view_cart(db, user)


def empty_cart(db: Session, cart: Cart) -> None:
    """Delete the lines of a locked cart. The caller commits."""
    if cart.restaurant_id is None:
        return
    for item in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)):
        db.delete(item)
    db.flush()  # lines must go before the cart stops naming the restaurant
    cart.restaurant_id = None
    cart.version += 1


def _empty_view() -> CartView:
    return CartView(
        restaurant_id=None,
        restaurant_name=None,
        items=[],
        subtotal=0,
        allergen_notice=None,
    )


def _restaurant(db: Session, restaurant_id: str) -> Restaurant:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise RestaurantNotFoundError("Restaurant not found")
    return restaurant


def _locked_cart(db: Session, user_id: uuid.UUID, create: bool) -> Cart | None:
    if create:
        # Safe when two first requests arrive together: only one row is inserted.
        db.execute(
            insert(Cart)
            .values(id=uuid.uuid4(), user_id=user_id)
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
    return db.scalar(
        select(Cart)
        .where(Cart.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _owned_item(
    db: Session, user_id: uuid.UUID, item_id: uuid.UUID
) -> tuple[Cart, CartItem]:
    """Another user's item looks exactly like a missing one."""
    cart = _locked_cart(db, user_id, create=False)
    if cart is not None:
        item = db.scalar(
            select(CartItem).where(CartItem.id == item_id, CartItem.cart_id == cart.id)
        )
        if item is not None:
            return cart, item
    raise CartItemNotFoundError


def _remove(db: Session, cart: Cart, item: CartItem) -> None:
    db.delete(item)
    db.flush()
    cart.version += 1
    remaining = db.scalar(select(CartItem.id).where(CartItem.cart_id == cart.id))
    if remaining is None:
        cart.restaurant_id = None


def _check_orderable(db: Session, user: User, dish: Dish) -> None:
    restaurant = _restaurant(db, dish.restaurant_id)
    check_city(user.profile.city, restaurant.city)
    ensure_open(restaurant)
    reasons = block_reasons(dish, user.profile.diet, user.profile.allergens)
    if reasons:
        diet = any(reason.code == "DIET" for reason in reasons)
        raise DishNotAllowedError(
            "DISH_NOT_ALLOWED",
            " ".join(reason.message for reason in reasons),
            "BR-02" if diet else "BR-01",
        )