import pytest
from sqlalchemy import func, select

from app.core.security import decode_access_token
from app.models import User

URL = "/api/eval/token"
PROFILE = {"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500}


def _users(session_factory) -> int:
    with session_factory() as db:
        return db.scalar(select(func.count()).select_from(User))


def _user(session_factory, token):
    with session_factory() as db:
        user = db.get(User, decode_access_token(token))
        return user.email, user.profile


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_every_diet_returns_only_a_token(client, session_factory, diet):
    response = client.post(URL, json={**PROFILE, "diet": diet})
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"token"}
    _, profile = _user(session_factory, response.json()["token"])
    assert profile.diet == diet


def test_profile_is_saved_as_supplied(client, session_factory):
    body = {
        "diet": "nonveg",
        "allergens": ["Peanuts", "peanut", "tree_nut"],
        "city": "bangalore",
        "budget": 750,
    }
    token = client.post(URL, json=body).json()["token"]
    email, profile = _user(session_factory, token)
    assert profile.allergens == ["peanut", "tree_nut"]
    assert (profile.city, profile.default_budget) == ("Bengaluru", 750)
    assert profile.address == "Evaluator placeholder address, Bengaluru"
    assert email.endswith("@eval.invalid")


def test_identical_requests_create_separate_users(client, session_factory):
    before = _users(session_factory)
    first = client.post(URL, json=PROFILE).json()["token"]
    second = client.post(URL, json=PROFILE).json()["token"]
    assert decode_access_token(first) != decode_access_token(second)
    assert _users(session_factory) == before + 2


def test_the_token_works_on_the_rest_api(client):
    token = client.post(URL, json=PROFILE).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/users/me", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "change",
    [
        {"diet": "keto"},
        {"allergens": ["sesame"]},
        {"allergens": ["dairy", "sesame"]},
        {"allergens": "dairy"},
        {"budget": -1},
        {"budget": "500"},
        {"budget": 1.5},
        {"budget": None},
        {"city": "Jaipur"},
        {"city": " "},
        {"email": "a@b.com"},
    ],
)
def test_invalid_input_creates_no_user(client, session_factory, change):
    before = _users(session_factory)
    response = client.post(URL, json={**PROFILE, **change})
    assert response.status_code == 422, response.text
    assert _users(session_factory) == before


@pytest.mark.parametrize("missing", list(PROFILE))
def test_every_field_is_required(client, session_factory, missing):
    before = _users(session_factory)
    body = {key: value for key, value in PROFILE.items() if key != missing}
    assert client.post(URL, json=body).status_code == 422
    assert _users(session_factory) == before