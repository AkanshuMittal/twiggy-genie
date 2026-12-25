"""Needs migration 0003. All data is rolled back by the session_factory fixture."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
)


def _restaurant(rid: str, **changes) -> Restaurant:
    values = dict(
        id=rid, name="Test", city="Delhi", cuisine="Test", description="d",
        lat=28.6, lng=77.2, rating=4, open_hours="10:00-23:00", is_open=True,
        price_band=2,
    )
    return Restaurant(**values | changes)


def _dish(did: str, rid: str, **changes) -> Dish:
    values = dict(
        id=did, restaurant_id=rid, name="Idli", veg_type="veg",
        jain_friendly=True, spice_level=1, allergens=[], price=100,
        prep_minutes=10, rating=4,
    )
    return Dish(**values | changes)


def _confirmation(w: dict, **changes) -> OrderConfirmation:
    values = dict(
        id=uuid.uuid4(), user_id=w["user"], cart_id=w["cart"],
        restaurant_id=w["r1"], cart_version=0, snapshot_hash="h", total=200,
        budget_limit=500, over_budget=False, requires_extra_approval=False,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    return OrderConfirmation(**values | changes)


def _order(w: dict, confirmation_id: uuid.UUID, **changes) -> Order:
    values = dict(
        user_id=w["user"], restaurant_id=w["r1"], confirmation_id=confirmation_id,
        total=200, delivery_address="12 Test Street", eta_minutes=30,
    )
    return Order(**values | changes)


def _line(w: dict, **changes) -> CartItem:
    values = dict(cart_id=w["cart"], restaurant_id=w["r1"], dish_id=w["d1"], quantity=2)
    return CartItem(**values | changes)


@pytest.fixture
def world(session_factory) -> dict:
    """Two users with carts, two restaurants with one dish each."""
    tag = uuid.uuid4().hex
    w = {
        "r1": f"TR1-{tag}", "r2": f"TR2-{tag}", "d1": f"TD1-{tag}", "d2": f"TD2-{tag}",
        "user": uuid.uuid4(), "other": uuid.uuid4(),
        "cart": uuid.uuid4(), "other_cart": uuid.uuid4(),
    }
    with session_factory() as db:
        db.add_all([_restaurant(w["r1"]), _restaurant(w["r2"])])
        db.add_all([_dish(w["d1"], w["r1"]), _dish(w["d2"], w["r2"])])
        for key in ("user", "other"):
            db.add(User(id=w[key], email=f"{key}-{tag}@example.com", password_hash="x"))
        db.add(Cart(id=w["cart"], user_id=w["user"], restaurant_id=w["r1"]))
        db.add(Cart(id=w["other_cart"], user_id=w["other"], restaurant_id=w["r1"]))
        db.commit()
    return w


def _violates(session_factory, constraint: str, action) -> None:
    with session_factory() as db:
        with pytest.raises(IntegrityError) as error:
            action(db)
            db.commit()
    assert error.value.orig.diag.constraint_name == constraint


def _placed_order(session_factory, w: dict, key: str | None = None) -> uuid.UUID:
    confirmation = _confirmation(w)
    order = _order(w, confirmation.id, id=uuid.uuid4(), idempotency_key=key)
    order.items = [
        OrderItem(
            restaurant_id=w["r1"], dish_id=w["d1"], dish_name="Idli",
            unit_price=100, quantity=2,
        )
    ]
    ids = (confirmation.id, order.id)
    with session_factory() as db:
        db.add_all([confirmation, order])
        db.commit()
    return ids[1]


def test_relationships_load(session_factory, world):
    with session_factory() as db:
        db.add(_line(world))
        db.commit()
    order_id = _placed_order(session_factory, world)

    with session_factory() as db:
        cart = db.get(Cart, world["cart"])
        assert cart.user.id == world["user"]
        assert [item.dish.id for item in cart.items] == [world["d1"]]
        order = db.get(Order, order_id)
        assert order.user.id == world["user"]
        assert order.confirmation.cart_id == world["cart"]
        assert [item.dish_name for item in order.items] == ["Idli"]
        assert order.placed_at is not None
        assert db.get(Restaurant, world["r1"]).dishes[0].id == world["d1"]


def test_order_item_snapshot_survives_menu_change(session_factory, world):
    order_id = _placed_order(session_factory, world)
    with session_factory() as db:
        dish = db.get(Dish, world["d1"])
        dish.name, dish.price = "Renamed", 999
        db.commit()
    with session_factory() as db:
        item = db.get(Order, order_id).items[0]
        assert (item.dish_name, item.unit_price) == ("Idli", 100)


def test_deleting_a_cart_deletes_its_lines(session_factory, world):
    with session_factory() as db:
        db.add(_line(world))
        db.commit()
    with session_factory() as db:
        db.delete(db.get(Cart, world["cart"]))
        db.commit()
        lines = db.scalars(select(CartItem).where(CartItem.cart_id == world["cart"]))
        assert lines.all() == []


def test_one_cart_per_user(session_factory, world):
    _violates(
        session_factory,
        "uq_carts_user_id",
        lambda db: db.add(Cart(user_id=world["user"])),
    )


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"dish_id": "d2"}, "fk_cart_items_dish_restaurant"),
        ({"dish_id": "d2", "restaurant_id": "r2"}, "fk_cart_items_cart_restaurant"),
        ({"dish_id": "missing"}, "fk_cart_items_dish_restaurant"),
        ({"quantity": 0}, "ck_cart_items_quantity_range"),
        ({"quantity": 101}, "ck_cart_items_quantity_range"),
    ],
)
def test_cart_line_constraints(session_factory, world, changes, constraint):
    changes = {key: world.get(value, value) for key, value in changes.items()}
    _violates(session_factory, constraint, lambda db: db.add(_line(world, **changes)))


def test_dish_appears_once_per_cart(session_factory, world):
    _violates(
        session_factory,
        "uq_cart_items_cart_dish",
        lambda db: db.add_all([_line(world), _line(world)]),
    )


def test_confirmation_cannot_use_another_users_cart(session_factory, world):
    _violates(
        session_factory,
        "fk_order_confirmations_cart_user",
        lambda db: db.add(_confirmation(world, cart_id=world["other_cart"])),
    )


@pytest.mark.parametrize("change", [("user_id", "other"), ("restaurant_id", "r2")])
def test_order_must_match_its_confirmation(session_factory, world, change):
    confirmation = _confirmation(world)
    confirmation_id = confirmation.id
    with session_factory() as db:
        db.add(confirmation)
        db.commit()
    field, value = change

    _violates(
        session_factory,
        "fk_orders_confirmation_user_restaurant",
        lambda db: db.add(_order(world, confirmation_id, **{field: world[value]})),
    )


def test_confirmation_creates_at_most_one_order(session_factory, world):
    order_id = _placed_order(session_factory, world)
    with session_factory() as db:
        confirmation_id = db.get(Order, order_id).confirmation_id
    _violates(
        session_factory,
        "uq_orders_confirmation_id",
        lambda db: db.add(_order(world, confirmation_id)),
    )


def test_idempotency_key_is_unique_per_user(session_factory, world):
    _placed_order(session_factory, world, key="same")
    with pytest.raises(IntegrityError) as error:
        _placed_order(session_factory, world, key="same")
    assert error.value.orig.diag.constraint_name == "uq_orders_user_key"


def test_orders_without_a_key_do_not_conflict(session_factory, world):
    assert _placed_order(session_factory, world) != _placed_order(session_factory, world)


def test_order_line_must_match_order_restaurant(session_factory, world):
    order_id = _placed_order(session_factory, world)
    line = dict(
        order_id=order_id, restaurant_id=world["r1"], dish_id=world["d2"],
        dish_name="x", unit_price=1, quantity=1,
    )
    _violates(
        session_factory,
        "fk_order_items_dish_restaurant",
        lambda db: db.add(OrderItem(**line)),
    )


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"allergens": ["sesame"]}, "ck_dishes_allergens_supported"),
        ({"empty_list_reviewed": True}, "ck_dishes_review_has_provenance"),
        ({"price": 0}, "ck_dishes_price_positive"),
    ],
)
def test_dish_constraints(session_factory, world, changes, constraint):
    dish = _dish(f"TD-{uuid.uuid4().hex}", world["r1"], **changes)
    _violates(session_factory, constraint, lambda db: db.add(dish))


def test_price_band_four_is_rejected(session_factory):
    restaurant = _restaurant(f"TR-{uuid.uuid4().hex}", price_band=4)
    _violates(
        session_factory,
        "ck_restaurants_price_band_range",
        lambda db: db.add(restaurant),
    )


def test_restaurant_with_dishes_cannot_be_deleted(session_factory, world):
    _violates(
        session_factory,
        "fk_dishes_restaurant",
        lambda db: db.execute(delete(Restaurant).where(Restaurant.id == world["r2"])),
    )