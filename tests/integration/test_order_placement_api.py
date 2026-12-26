import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.core.cities import CITY_REFERENCE_POINTS
from app.db.session import get_session_factory
from app.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)
from app.schemas.order_placement import PlaceOrderRequest
from app.services import cart_service, order_service, preview_service
from tests.integration.test_order_preview_api import (  # noqa: F401 (fixtures)
    _add,
    _change,
    _move,
    _preview,
    account,
    shop,
)

ORDERS = "/api/orders"


@pytest.fixture
def ready(client, account, shop):  # noqa: F811
    """A user with two paneer in the cart and a fresh preview."""
    headers, email = account()
    _add(client, headers, shop["paneer"], 2)
    return headers, email, _preview(client, headers)["confirmation_id"]


def _place(client, headers, confirmation_id, **body):
    body = {"confirmation_id": confirmation_id, **body}
    return client.post(ORDERS, json=body, headers=headers)


def _code(response) -> str:
    return response.json()["detail"]["code"]


def _state(session_factory, email, confirmation_id):
    """(number of orders, confirmation used?)"""
    with session_factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == email))
        count = db.scalar(
            select(func.count()).select_from(Order).where(Order.user_id == user_id)
        )
        confirmation = db.get(OrderConfirmation, uuid.UUID(confirmation_id))
        return count, confirmation.used_at is not None


def test_authentication_is_required(client):
    assert client.post(ORDERS, json={}).status_code == 401


def test_normal_order(client, ready, session_factory):
    headers, email, confirmation_id = ready
    response = _place(client, headers, confirmation_id)
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PLACED"
    assert (order["subtotal"], order["delivery_fee"], order["total"]) == (400, 20, 420)
    assert order["items"] == [
        {
            "dish_id": order["items"][0]["dish_id"],
            "name": "paneer",
            "unit_price": 200,
            "quantity": 2,
            "line_total": 400,
        }
    ]
    assert order["delivery_address"] == "12 Test Street"
    assert client.get("/api/cart", headers=headers).json()["items"] == []
    assert _state(session_factory, email, confirmation_id) == (1, True)


@pytest.mark.parametrize(
    "extra",
    [
        {"total": 1},
        {"delivery_fee": 0},
        {"acknowledge_high_value": "true"},
        {"acknowledge_high_value": 1},
        {"idempotency_key": ""},
        {"idempotency_key": "a" * 201},
        {"idempotency_key": "a\x00b"},
    ],
)
def test_invalid_input(client, ready, extra):
    headers, _, confirmation_id = ready
    assert _place(client, headers, confirmation_id, **extra).status_code == 422


def test_high_value_needs_acknowledgement(
    client, account, shop, session_factory  # noqa: F811
):
    headers, email = account()
    _add(client, headers, shop["paneer"], 11)
    confirmation_id = _preview(client, headers)["confirmation_id"]
    for body in ({}, {"acknowledge_high_value": False}):
        response = _place(client, headers, confirmation_id, **body)
        assert response.status_code == 409
        assert _code(response) == "HIGH_VALUE_APPROVAL_REQUIRED"
    assert _state(session_factory, email, confirmation_id) == (0, False)

    response = _place(client, headers, confirmation_id, acknowledge_high_value=True)
    assert response.status_code == 201, response.text
    assert response.json()["total"] == 2220


def test_invented_and_foreign_confirmations(client, ready, account, session_factory):  # noqa: F811
    headers, email, confirmation_id = ready
    intruder, _ = account()
    for who, target in ((intruder, confirmation_id), (headers, str(uuid.uuid4()))):
        response = _place(client, who, target)
        assert response.status_code == 409
        assert _code(response) == "CONFIRMATION_INVALID"
    assert _state(session_factory, email, confirmation_id) == (0, False)


def test_expired_confirmation(client, ready, session_factory):
    headers, email, confirmation_id = ready
    now = datetime.now(timezone.utc)
    _change(
        session_factory,
        OrderConfirmation,
        uuid.UUID(confirmation_id),
        created_at=now - timedelta(minutes=10),
        expires_at=now - timedelta(minutes=5),
    )
    assert _code(_place(client, headers, confirmation_id)) == "CONFIRMATION_INVALID"
    assert _state(session_factory, email, confirmation_id) == (0, False)


def test_retry_reuse_and_key_conflict(client, ready, shop, session_factory):  # noqa: F811
    headers, email, confirmation_id = ready
    first = _place(client, headers, confirmation_id, idempotency_key="k1")
    assert first.status_code == 201

    retry = _place(client, headers, confirmation_id, idempotency_key="k1")
    assert retry.status_code == 200
    assert retry.json() == first.json()

    for body in ({}, {"idempotency_key": "other"}):
        response = _place(client, headers, confirmation_id, **body)
        assert _code(response) == "CONFIRMATION_REUSED"
        assert response.json()["detail"]["order_id"] == first.json()["order_id"]

    _add(client, headers, shop["naan"])
    second = _preview(client, headers)["confirmation_id"]
    response = _place(client, headers, second, idempotency_key="k1")
    assert _code(response) == "IDEMPOTENCY_KEY_CONFLICT"
    assert _state(session_factory, email, second) == (1, False)


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ("cart", 409, "CONFIRMATION_INVALID"),
        ("price", 409, "CONFIRMATION_INVALID"),
        ("distance", 409, "CONFIRMATION_INVALID"),
        ("closed", 409, "RESTAURANT_CLOSED"),
        ("city", 409, "CITY_MISMATCH"),
        ("diet", 422, "DISH_NOT_ALLOWED"),
        ("allergen", 422, "DISH_NOT_ALLOWED"),
        ("unserviceable", 422, "RESTAURANT_UNSERVICEABLE"),
    ],
)
def test_everything_is_rechecked(
    client, ready, shop, session_factory, signup_data, change, status, code  # noqa: F811
):
    headers, email, confirmation_id = ready
    if change == "cart":
        _add(client, headers, shop["paneer"], 3)
    elif change == "price":
        _change(session_factory, Dish, shop["paneer"], price=250)
    elif change == "distance":
        _move(session_factory, shop, 3)
    elif change == "unserviceable":
        _move(session_factory, shop, 13)
    elif change == "closed":
        _change(session_factory, Restaurant, shop["restaurant"], is_open=False)
    elif change == "diet":
        _change(session_factory, Dish, shop["paneer"], veg_type="nonveg")
    else:
        extra = {"city": "Mumbai"} if change == "city" else {"allergens": ["dairy"]}
        profile = signup_data(**{"diet": "veg", "allergens": [], **extra})
        del profile["email"], profile["password"]
        assert client.put("/api/users/me", json=profile, headers=headers).status_code == 200

    response = _place(client, headers, confirmation_id)
    assert response.status_code == status, response.text
    assert _code(response) == code
    assert _state(session_factory, email, confirmation_id) == (0, False)


def test_a_failed_transaction_changes_nothing(
    client, ready, session_factory, monkeypatch
):
    headers, email, confirmation_id = ready

    def broken(db, cart):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(order_service, "empty_cart", broken)
    with pytest.raises(RuntimeError):
        _place(client, headers, confirmation_id)

    assert _state(session_factory, email, confirmation_id) == (0, False)
    assert client.get("/api/cart", headers=headers).json()["items"]
    monkeypatch.undo()


@pytest.mark.parametrize("key", ["k1", None])
def test_unique_violation_falls_back_to_the_existing_order(
    client, ready, session_factory, monkeypatch, key
):
    """A request whose checks ran on stale data must be stopped by the database."""
    headers, email, confirmation_id = ready
    target = uuid.UUID(confirmation_id)
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        _, stale_quote = preview_service.ensure_usable(db, user, target)
    body = {"idempotency_key": key} if key else {}
    first = _place(client, headers, confirmation_id, **body)
    assert first.status_code == 201, first.text

    # For one attempt only, hide the order that already exists.
    real_find = order_service._find
    real_usable = preview_service.ensure_usable
    real_create = order_service._create
    misses = {"find": 1 if key else 0, "usable": 1}
    violations = []

    def find_once_blind(*args):
        if misses["find"]:
            misses["find"] -= 1
            return None
        return real_find(*args)

    def usable_once_stale(db, user, wanted):
        if misses["usable"]:
            misses["usable"] -= 1
            return db.get(OrderConfirmation, wanted), stale_quote
        return real_usable(db, user, wanted)

    def create_and_record(*args):
        try:
            return real_create(*args)
        except IntegrityError as error:
            violations.append(error.orig.diag.constraint_name)
            raise

    monkeypatch.setattr(order_service, "_find", find_once_blind)
    monkeypatch.setattr(preview_service, "ensure_usable", usable_once_stale)
    monkeypatch.setattr(order_service, "_create", create_and_record)

    response = _place(client, headers, confirmation_id, **body)

    # PostgreSQL itself refused the duplicate insert.
    assert len(violations) == 1
    assert violations[0] in {"uq_orders_confirmation_id", "uq_orders_user_key"}
    if key:
        assert response.status_code == 200, response.text
        assert response.json() == first.json()
    else:
        assert _code(response) == "CONFIRMATION_REUSED"
        assert response.json()["detail"]["order_id"] == first.json()["order_id"]
    assert _state(session_factory, email, confirmation_id) == (1, True)


def test_malformed_confirmation_id_is_a_standard_422(client, ready):
    headers, _, _ = ready
    response = _place(client, headers, "not-a-uuid")
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "confirmation_id"]


# --- concurrency ---
# Parallel requests need separate real connections, so this test must commit.
# It deletes exactly the rows it created.


@pytest.fixture
def committed():
    tag = uuid.uuid4().hex[:12]
    restaurant_id, dish_id, user_id = f"R-c-{tag}", f"D-c-{tag}", uuid.uuid4()
    lat, lng = CITY_REFERENCE_POINTS["Delhi"]
    sessions = get_session_factory()
    try:
        with sessions() as db:
            db.add(
                Restaurant(
                    id=restaurant_id, name="c", city="Delhi", cuisine="Test",
                    description="d", lat=lat, lng=lng, rating=4,
                    open_hours="10:00-23:00", is_open=True, price_band=2,
                )
            )
            db.flush()
            db.add(
                Dish(
                    id=dish_id, restaurant_id=restaurant_id, name="c", veg_type="veg",
                    jain_friendly=False, spice_level=1, allergens=["dairy"],
                    price=100, prep_minutes=10, rating=4,
                )
            )
            user = User(
                id=user_id,
                email=f"test-{tag}@example.com",
                password_hash="not-a-real-hash",
                profile=UserProfile(
                    full_name="c", address="a", city="Delhi", diet="veg",
                    allergens=[], default_budget=500,
                ),
            )
            db.add(user)
            db.commit()
            cart_service.set_quantity(db, user, dish_id, 1)
            view = preview_service.create_preview(db, user, None)
        yield user_id, view.confirmation_id
    finally:
        with sessions() as db:
            orders = select(Order.id).where(Order.user_id == user_id)
            carts = select(Cart.id).where(Cart.user_id == user_id)
            db.execute(delete(OrderItem).where(OrderItem.order_id.in_(orders)))
            db.execute(delete(Order).where(Order.user_id == user_id))
            db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id == user_id))
            db.execute(delete(CartItem).where(CartItem.cart_id.in_(carts)))
            db.execute(delete(Cart).where(Cart.user_id == user_id))
            db.execute(delete(UserProfile).where(UserProfile.user_id == user_id))
            db.execute(delete(User).where(User.id == user_id))
            db.execute(delete(Dish).where(Dish.id == dish_id))
            db.execute(delete(Restaurant).where(Restaurant.id == restaurant_id))
            db.commit()


@pytest.mark.parametrize("key", ["same-key", None])
def test_concurrent_requests_create_one_order(committed, key):
    user_id, confirmation_id = committed
    request = PlaceOrderRequest(confirmation_id=confirmation_id, idempotency_key=key)

    def attempt(_):
        with get_session_factory()() as db:
            user = db.get(User, user_id)
            try:
                view, created = order_service.place_order(db, user, request)
            except order_service.OrderError as error:
                return error.code, None
            return ("created" if created else "replayed"), view.order_id

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    outcomes = sorted(outcome for outcome, _ in results)
    if key:
        assert outcomes == ["created", "replayed", "replayed", "replayed"]
        assert len({order_id for _, order_id in results}) == 1
    else:
        assert outcomes == ["CONFIRMATION_REUSED"] * 3 + ["created"]
    with get_session_factory()() as db:
        count = select(func.count()).select_from(Order).where(Order.user_id == user_id)
        assert db.scalar(count) == 1