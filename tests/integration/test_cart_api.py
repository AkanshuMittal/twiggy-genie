import uuid

import pytest
from sqlalchemy import select

from app.core.cities import CITY_REFERENCE_POINTS
from app.models import Cart, Dish, Restaurant, User
from app.services import cart_service

CART = "/api/cart"
ITEMS = "/api/cart/items"


@pytest.fixture
def shop(session_factory) -> dict:
    tag = uuid.uuid4().hex[:12]
    ids = {name: f"R-{name}-{tag}" for name in ("main", "other", "closed", "mumbai")}
    for name in ("paneer", "lassi", "chicken", "idli", "other_dish", "closed_dish", "far_dish"):
        ids[name] = f"D-{name}-{tag}"
    lat, lng = CITY_REFERENCE_POINTS["Delhi"]

    def restaurant(key, **changes):
        values = dict(
            id=ids[key], name=key, city="Delhi", cuisine="Test", description="d",
            lat=lat, lng=lng, rating=4, open_hours="10:00-23:00", is_open=True,
            price_band=2,
        )
        return Restaurant(**values | changes)

    def dish(key, restaurant_key="main", **changes):
        values = dict(
            id=ids[key], restaurant_id=ids[restaurant_key], name=key,
            veg_type="veg", jain_friendly=False, spice_level=1,
            allergens=["dairy"], price=200, prep_minutes=20, rating=4,
        )
        return Dish(**values | changes)

    with session_factory() as db:
        db.add_all(
            [
                restaurant("main"),
                restaurant("other"),
                restaurant("closed", is_open=False),
                dish("paneer"),
                dish("lassi", price=90),
                dish("chicken", veg_type="nonveg"),
                dish("idli", allergens=[]),
                dish("other_dish", "other"),
                dish("closed_dish", "closed"),
                restaurant(
                    "mumbai", city="Mumbai",
                    lat=CITY_REFERENCE_POINTS["Mumbai"][0],
                    lng=CITY_REFERENCE_POINTS["Mumbai"][1],
                ),
                dish("far_dish", "mumbai"),
            ]
        )
        db.commit()
    return ids


@pytest.fixture
def auth(client, signup_data):
    def build(**profile) -> dict:
        data = signup_data(**{"diet": "nonveg", "allergens": [], **profile})
        assert client.post("/api/auth/signup", json=data).status_code == 201
        login = client.post(
            "/api/auth/login",
            json={"email": data["email"], "password": data["password"]},
        )
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    return build


def _add(client, headers, dish_id, quantity=1):
    body = {"dish_id": dish_id, "quantity": quantity}
    return client.post(ITEMS, json=body, headers=headers)


def _cart(client, headers) -> dict:
    response = client.get(CART, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", CART, None),
        ("POST", ITEMS, {"dish_id": "D0001", "quantity": 1}),
        ("PATCH", f"{ITEMS}/{uuid.uuid4()}", {"quantity": 1}),
        ("DELETE", f"{ITEMS}/{uuid.uuid4()}", None),
        ("DELETE", CART, None),
    ],
)
def test_authentication_is_required(client, method, path, body):
    assert client.request(method, path, json=body).status_code == 401


def test_empty_cart(client, auth, session_factory):
    cart = _cart(client, auth())
    assert cart == {
        "restaurant_id": None, "restaurant_name": None, "items": [],
        "subtotal": 0, "allergen_notice": None,
    }


def test_add_view_and_subtotal(client, auth, shop):
    headers = auth()
    assert _add(client, headers, shop["paneer"], 2).status_code == 200
    assert _add(client, headers, shop["lassi"], 3).status_code == 200
    cart = _cart(client, headers)
    assert cart["restaurant_id"] == shop["main"]
    assert cart["subtotal"] == 2 * 200 + 3 * 90
    assert [(i["name"], i["line_total"]) for i in cart["items"]] == [
        ("lassi", 270), ("paneer", 400),
    ]


def test_adding_again_sets_the_quantity_without_a_second_line(client, auth, shop):
    headers = auth()
    _add(client, headers, shop["paneer"], 2)
    cart = _add(client, headers, shop["paneer"], 3).json()
    assert [i["quantity"] for i in cart["items"]] == [3]
    assert cart["subtotal"] == 600


def test_update_remove_and_version(client, auth, shop, session_factory):
    headers = auth()
    item_id = _add(client, headers, shop["paneer"]).json()["items"][0]["item_id"]

    def version() -> int:
        with session_factory() as db:
            return db.scalar(
                select(Cart.version).where(Cart.restaurant_id == shop["main"])
            )

    assert version() == 1
    response = client.patch(f"{ITEMS}/{item_id}", json={"quantity": 4}, headers=headers)
    assert response.json()["subtotal"] == 800
    assert version() == 2
    client.patch(f"{ITEMS}/{item_id}", json={"quantity": 4}, headers=headers)
    assert version() == 2  # no real change

    response = client.delete(f"{ITEMS}/{item_id}", headers=headers)
    assert response.json()["items"] == []
    assert response.json()["restaurant_id"] is None


def test_clear_then_order_elsewhere(client, auth, shop):
    headers = auth()
    _add(client, headers, shop["paneer"])
    _add(client, headers, shop["lassi"])
    response = client.delete(CART, headers=headers)
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert client.delete(CART, headers=headers).status_code == 200  # repeatable
    assert _add(client, headers, shop["other_dish"]).status_code == 200


@pytest.mark.parametrize("quantity", [0, -1, 101, 1.5, "2"])
def test_invalid_quantity(client, auth, shop, quantity):
    headers = auth()
    assert _add(client, headers, shop["paneer"], quantity).status_code == 422
    item_id = _add(client, headers, shop["paneer"]).json()["items"][0]["item_id"]
    response = client.patch(
        f"{ITEMS}/{item_id}", json={"quantity": quantity}, headers=headers
    )
    assert response.status_code == 422
    assert _cart(client, headers)["items"][0]["quantity"] == 1


def test_client_price_is_rejected(client, auth, shop):
    body = {"dish_id": shop["paneer"], "quantity": 1, "price": 1}
    assert client.post(ITEMS, json=body, headers=auth()).status_code == 422


def test_missing_and_invalid_ids(client, auth, shop):
    headers = auth()
    assert _add(client, headers, "D-missing").status_code == 404
    missing = f"{ITEMS}/{uuid.uuid4()}"
    assert client.delete(missing, headers=headers).status_code == 404
    response = client.patch(missing, json={"quantity": 1}, headers=headers)
    assert response.status_code == 404
    assert client.delete(f"{ITEMS}/not-a-uuid", headers=headers).status_code == 422


@pytest.mark.parametrize(
    ("profile", "dish", "status", "code", "rule"),
    [
        ({}, "closed_dish", 409, "RESTAURANT_CLOSED", "BR-08"),
        ({"diet": "veg"}, "chicken", 422, "DISH_NOT_ALLOWED", "BR-02"),
        ({"allergens": ["dairy"]}, "paneer", 422, "DISH_NOT_ALLOWED", "BR-01"),
        ({"allergens": ["peanut"]}, "idli", 422, "DISH_NOT_ALLOWED", "BR-01"),
    ],
)
def test_ineligible_dishes(client, auth, shop, profile, dish, status, code, rule):
    headers = auth(**profile)
    response = _add(client, headers, shop[dish])
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert response.json()["detail"]["rule"] == rule
    assert _cart(client, headers)["items"] == []


def test_another_restaurant_is_refused_and_cart_is_kept(client, auth, shop):
    headers = auth()
    _add(client, headers, shop["paneer"], 2)
    response = _add(client, headers, shop["other_dish"])
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "DIFFERENT_RESTAURANT"
    cart = _cart(client, headers)
    assert [i["dish_id"] for i in cart["items"]] == [shop["paneer"]]


def test_users_cannot_touch_each_others_carts(client, auth, shop):
    owner, intruder = auth(), auth()
    item_id = _add(client, owner, shop["paneer"]).json()["items"][0]["item_id"]
    url = f"{ITEMS}/{item_id}"

    for response in (
        client.patch(url, json={"quantity": 9}, headers=intruder),
        client.delete(url, headers=intruder),
    ):
        assert response.status_code == 404
    client.delete(CART, headers=intruder)
    assert _cart(client, intruder)["items"] == []
    assert _cart(client, owner)["items"][0]["quantity"] == 1


def test_closed_after_adding_blocks_changes_but_not_removal(
    client, auth, shop, session_factory
):
    headers = auth()
    item_id = _add(client, headers, shop["paneer"]).json()["items"][0]["item_id"]
    with session_factory() as db:
        db.get(Restaurant, shop["main"]).is_open = False
        db.commit()

    line = _cart(client, headers)["items"][0]
    assert line["allowed"] is False and "closed" in line["blocked_reason"]
    url = f"{ITEMS}/{item_id}"
    response = client.patch(url, json={"quantity": 2}, headers=headers)
    assert response.status_code == 409
    assert client.delete(url, headers=headers).status_code == 200


def test_price_comes_from_the_database(client, auth, shop, session_factory):
    headers = auth()
    _add(client, headers, shop["paneer"], 2)
    with session_factory() as db:
        db.get(Dish, shop["paneer"]).price = 250
        db.commit()
    assert _cart(client, headers)["subtotal"] == 500


def test_service_quantity_zero_removes_a_blocked_dish(
    client, auth, shop, session_factory, signup_data
):
    data = signup_data(diet="nonveg", allergens=[])
    client.post("/api/auth/signup", json=data)
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == data["email"].lower()))
        cart_service.set_quantity(db, user, shop["chicken"], 1)
        user.profile.diet = "veg"
        db.commit()
        assert cart_service.set_quantity(db, user, shop["chicken"], 0).items == []


@pytest.mark.parametrize(
    ("city", "dish", "status", "code"),
    [
        ("new delhi", "paneer", 200, None),
        ("Bombay", "far_dish", 200, None),
        ("Delhi", "far_dish", 409, "CITY_MISMATCH"),
        ("Mumbai", "paneer", 409, "CITY_MISMATCH"),
        ("Jaipur", "paneer", 422, "UNSUPPORTED_CITY"),
    ],
)
def test_city_must_match_the_profile(client, auth, shop, city, dish, status, code):
    headers = auth(city=city)
    response = _add(client, headers, shop[dish])
    assert response.status_code == status, response.text
    if code:
        assert response.json()["detail"]["code"] == code
        assert _cart(client, headers)["items"] == []


def test_client_cannot_supply_a_city(client, auth, shop):
    body = {"dish_id": shop["far_dish"], "quantity": 1, "city": "Mumbai"}
    assert client.post(ITEMS, json=body, headers=auth()).status_code == 422


def test_profile_city_change_blocks_changes_but_not_removal(
    client, auth, shop, signup_data
):
    headers = auth()
    item_id = _add(client, headers, shop["paneer"]).json()["items"][0]["item_id"]
    profile = signup_data(diet="nonveg", allergens=[], city="Mumbai")
    del profile["email"], profile["password"]
    assert client.put("/api/users/me", json=profile, headers=headers).status_code == 200

    assert _cart(client, headers)["items"][0]["allowed"] is False
    url = f"{ITEMS}/{item_id}"
    response = client.patch(url, json={"quantity": 2}, headers=headers)
    assert response.json()["detail"]["code"] == "CITY_MISMATCH"
    assert client.delete(url, headers=headers).status_code == 200