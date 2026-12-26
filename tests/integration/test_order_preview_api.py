import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.cities import CITY_REFERENCE_POINTS
from app.core.config import get_settings
from app.models import Dish, Order, OrderConfirmation, Restaurant, User
from app.services import preview_service

PREVIEW = "/api/orders/preview"
CONFIRMATIONS = "/api/orders/confirmations"


@pytest.fixture
def shop(session_factory) -> dict:
    tag = uuid.uuid4().hex[:12]
    ids = {"restaurant": f"R-{tag}", "paneer": f"D-paneer-{tag}", "naan": f"D-naan-{tag}"}
    lat, lng = CITY_REFERENCE_POINTS["Delhi"]

    def dish(key, price, prep):
        return Dish(
            id=ids[key], restaurant_id=ids["restaurant"], name=key, veg_type="veg",
            jain_friendly=False, spice_level=1, allergens=["dairy"], price=price,
            prep_minutes=prep, rating=4,
        )

    with session_factory() as db:
        db.add(
            Restaurant(
                id=ids["restaurant"], name="r", city="Delhi", cuisine="Test",
                description="d", lat=lat, lng=lng, rating=4,
                open_hours="10:00-23:00", is_open=True, price_band=2,
            )
        )
        db.add_all([dish("paneer", 200, 25), dish("naan", 40, 10)])
        db.commit()
    return ids


@pytest.fixture
def account(client, signup_data):
    def build(**profile) -> tuple[dict, str]:
        data = signup_data(**{"diet": "veg", "allergens": [], **profile})
        assert client.post("/api/auth/signup", json=data).status_code == 201
        login = client.post(
            "/api/auth/login",
            json={"email": data["email"], "password": data["password"]},
        )
        token = login.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}, data["email"].lower()

    return build


def _add(client, headers, dish_id, quantity=1):
    body = {"dish_id": dish_id, "quantity": quantity}
    assert client.post("/api/cart/items", json=body, headers=headers).status_code == 200


def _preview(client, headers, **body) -> dict:
    response = client.post(PREVIEW, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _status(client, headers, confirmation_id) -> dict:
    response = client.get(f"{CONFIRMATIONS}/{confirmation_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _change(session_factory, model, key, **values):
    with session_factory() as db:
        row = db.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        db.commit()


def test_authentication_is_required(client):
    assert client.post(PREVIEW).status_code == 401
    assert client.get(f"{CONFIRMATIONS}/{uuid.uuid4()}").status_code == 401


def test_valid_preview_totals_eta_and_no_side_effects(
    client, account, shop, session_factory
):
    headers, email = account()
    _add(client, headers, shop["paneer"], 2)
    _add(client, headers, shop["naan"], 3)
    cart_before = client.get("/api/cart", headers=headers).json()

    response = client.post(PREVIEW, headers=headers)  # the body is optional
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "ACTIVE"
    assert body["subtotal"] == 2 * 200 + 3 * 40
    assert body["delivery_fee"] == 20
    assert body["total"] == body["subtotal"] + 20
    assert body["eta_minutes"] == 25  # longest preparation; the travel distance is 0
    assert body["delivery_address"] == "12 Test Street"
    assert body["budget_limit"] == 500 and body["over_budget"] is True
    assert body["requires_extra_approval"] is False
    assert "Nothing has been ordered" in body["message"]

    assert client.get("/api/cart", headers=headers).json() == cart_before
    with session_factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == email))
        orders = select(func.count()).select_from(Order).where(Order.user_id == user_id)
        assert db.scalar(orders) == 0
        stored = db.get(OrderConfirmation, uuid.UUID(body["confirmation_id"]))
        assert stored.user_id == user_id and stored.used_at is None
        assert stored.expires_at - stored.created_at == timedelta(minutes=5)

    assert _status(client, headers, body["confirmation_id"])["status"] == "ACTIVE"
    assert _preview(client, headers)["confirmation_id"] != body["confirmation_id"]


def test_stated_budget_replaces_the_profile_budget(client, account, shop):
    headers, _ = account()
    _add(client, headers, shop["paneer"])
    assert _preview(client, headers, max_total=219)["over_budget"] is True
    assert _preview(client, headers, max_total=220)["over_budget"] is False


@pytest.mark.parametrize("body", [{"max_total": 0}, {"max_total": "9"}, {"total": 1}])
def test_invalid_preview_input(client, account, body):
    headers, _ = account()
    assert client.post(PREVIEW, json=body, headers=headers).status_code == 422


@pytest.mark.parametrize(
    ("price", "total", "needed"), [(198, 2000, False), (199, 2010, True)]
)
def test_extra_approval_uses_the_final_total(
    client, account, shop, session_factory, price, total, needed
):
    headers, _ = account()
    _change(session_factory, Dish, shop["paneer"], price=price)
    _add(client, headers, shop["paneer"], 10)
    body = _preview(client, headers)
    assert body["total"] == total
    assert body["requires_extra_approval"] is needed
    assert ("second" in body["message"]) is needed


def test_empty_cart(client, account, shop):
    headers, _ = account()
    for _ in range(2):
        response = client.post(PREVIEW, headers=headers)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "EMPTY_CART"
        _add(client, headers, shop["paneer"])
        client.delete("/api/cart", headers=headers)


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ("closed", 409, "RESTAURANT_CLOSED"),
        ("city", 409, "CITY_MISMATCH"),
        ("diet", 422, "DISH_NOT_ALLOWED"),
        ("allergen", 422, "DISH_NOT_ALLOWED"),
    ],
)
def test_rules_are_rechecked_at_preview(
    client, account, shop, session_factory, signup_data, change, status, code
):
    headers, _ = account()
    _add(client, headers, shop["paneer"])
    confirmation_id = _preview(client, headers)["confirmation_id"]

    if change == "closed":
        _change(session_factory, Restaurant, shop["restaurant"], is_open=False)
    elif change == "diet":
        _change(session_factory, Dish, shop["paneer"], veg_type="nonveg")
    else:
        extra = {"city": "Mumbai"} if change == "city" else {"allergens": ["dairy"]}
        profile = signup_data(**{"diet": "veg", "allergens": [], **extra})
        del profile["email"], profile["password"]
        assert client.put("/api/users/me", json=profile, headers=headers).status_code == 200

    response = client.post(PREVIEW, headers=headers)
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code
    old = _status(client, headers, confirmation_id)
    assert old["status"] == "OUTDATED" and old["items"] is None


@pytest.mark.parametrize("change", ["quantity", "price", "address"])
def test_a_changed_cart_price_or_address_outdates_it(
    client, account, shop, session_factory, signup_data, change
):
    headers, _ = account()
    _add(client, headers, shop["paneer"])
    confirmation_id = _preview(client, headers)["confirmation_id"]
    if change == "quantity":
        _add(client, headers, shop["paneer"], 2)
    elif change == "price":
        _change(session_factory, Dish, shop["paneer"], price=250)
    else:
        profile = signup_data(diet="veg", allergens=[], address="9 New Road")
        del profile["email"], profile["password"]
        client.put("/api/users/me", json=profile, headers=headers)
    assert _status(client, headers, confirmation_id)["status"] == "OUTDATED"


def test_only_the_owner_can_see_or_use_it(client, account, shop, session_factory):
    owner, _ = account()
    intruder, intruder_email = account()
    _add(client, owner, shop["paneer"])
    confirmation_id = _preview(client, owner)["confirmation_id"]

    url = f"{CONFIRMATIONS}/{confirmation_id}"
    assert client.get(url, headers=intruder).status_code == 404
    assert client.get(f"{CONFIRMATIONS}/{uuid.uuid4()}", headers=owner).status_code == 404
    assert client.get(f"{CONFIRMATIONS}/abc", headers=owner).status_code == 422
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == intruder_email))
        with pytest.raises(preview_service.PreviewError) as error:
            preview_service.ensure_usable(db, user, uuid.UUID(confirmation_id))
    assert error.value.code == "CONFIRMATION_NOT_FOUND"


@pytest.mark.parametrize(
    ("state", "status", "code"),
    [("expired", "EXPIRED", "CONFIRMATION_INVALID"), ("used", "USED", "CONFIRMATION_REUSED")],
)
def test_expired_or_used_cannot_be_used(
    client, account, shop, session_factory, state, status, code
):
    headers, email = account()
    _add(client, headers, shop["paneer"])
    confirmation_id = uuid.UUID(_preview(client, headers)["confirmation_id"])
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        confirmation, quote = preview_service.ensure_usable(db, user, confirmation_id)
        assert confirmation.total == quote.total == 220
        assert confirmation.delivery_fee == 20

    now = datetime.now(timezone.utc)
    changes = (
        {"created_at": now - timedelta(minutes=10), "expires_at": now - timedelta(minutes=5)}
        if state == "expired"
        else {"used_at": now}
    )
    _change(session_factory, OrderConfirmation, confirmation_id, **changes)

    assert _status(client, headers, confirmation_id)["status"] == status
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        with pytest.raises(preview_service.PreviewError) as error:
            preview_service.ensure_usable(db, user, confirmation_id)
    assert error.value.code == code


def _move(session_factory, shop, km):
    """Put the test restaurant about `km` north of the Delhi reference point."""
    lat = CITY_REFERENCE_POINTS["Delhi"][0] + km / 111.195
    _change(session_factory, Restaurant, shop["restaurant"], lat=lat)


@pytest.mark.parametrize(("km", "fee"), [(1, 20), (3, 30), (7, 40), (11, 50)])
def test_fee_follows_distance(client, account, shop, session_factory, km, fee):
    headers, _ = account()
    _add(client, headers, shop["paneer"])
    _move(session_factory, shop, km)
    body = _preview(client, headers)
    assert (body["delivery_fee"], body["total"]) == (fee, 200 + fee)


def test_unserviceable_restaurant(client, account, shop, session_factory):
    headers, _ = account()
    _add(client, headers, shop["paneer"])
    confirmation_id = _preview(client, headers)["confirmation_id"]
    _move(session_factory, shop, 13)
    response = client.post(PREVIEW, headers=headers)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "RESTAURANT_UNSERVICEABLE"
    assert _status(client, headers, confirmation_id)["status"] == "OUTDATED"


@pytest.mark.parametrize("change", ["distance", "stored_total", "config"])
def test_a_changed_fee_or_distance_rejects_the_confirmation(
    client, account, shop, session_factory, monkeypatch, change
):
    headers, email = account()
    _add(client, headers, shop["paneer"])
    confirmation_id = uuid.UUID(_preview(client, headers)["confirmation_id"])
    if change == "distance":
        _move(session_factory, shop, 3)
    elif change == "stored_total":
        _change(session_factory, OrderConfirmation, confirmation_id, total=200)
    else:
        monkeypatch.setenv("DELIVERY_FEE_BANDS", "[[12, 99]]")
        get_settings.cache_clear()
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        with pytest.raises(preview_service.PreviewError) as error:
            preview_service.ensure_usable(db, user, confirmation_id)
    assert error.value.code == "CONFIRMATION_INVALID"


def test_client_cannot_send_a_fee(client, account):
    headers, _ = account()
    response = client.post(PREVIEW, json={"delivery_fee": 0}, headers=headers)
    assert response.status_code == 422