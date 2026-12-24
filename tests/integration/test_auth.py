import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.security import create_access_token
from app.schemas.user_schemas import ProfileData
from app.services.user_service import create_user, get_user_by_email

PROFILE_KEYS = ("full_name", "address", "city", "diet", "allergens", "default_budget")


def _register(client, data) -> tuple[dict, dict]:
    """Sign up and log in. Return the user body and the auth headers."""
    created = client.post("/api/auth/signup", json=data)
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/auth/login",
        json={"email": data["email"], "password": data["password"]},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return created.json(), headers


def _profile(data, **changes) -> dict:
    return {key: data[key] for key in PROFILE_KEYS} | changes


def test_signup_succeeds_without_exposing_password(client, signup_data):
    data = signup_data()
    response = client.post("/api/auth/signup", json=data)

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == data["email"]
    assert body["allergens"] == ["peanut"]
    assert "password" not in body and "password_hash" not in body
    assert data["password"] not in response.text


def test_duplicate_email_is_rejected_ignoring_case(client, signup_data):
    data = signup_data()
    assert client.post("/api/auth/signup", json=data).status_code == 201

    again = signup_data(email=data["email"].upper())
    assert client.post("/api/auth/signup", json=again).status_code == 409


def test_password_is_stored_hashed(client, signup_data, session_factory):
    data = signup_data()
    client.post("/api/auth/signup", json=data)

    with session_factory() as db:
        user = get_user_by_email(db, data["email"])
        assert user.password_hash != data["password"]
        assert user.password_hash.startswith("$argon2id$")


def test_user_and_profile_are_created_atomically(signup_data, session_factory):
    data = signup_data()
    # model_construct skips validation, so only the database can reject this.
    bad_profile = ProfileData.model_construct(**_profile(data, diet="keto"))

    with session_factory() as db:
        with pytest.raises(IntegrityError):
            create_user(db, data["email"], data["password"], bad_profile)
    with session_factory() as db:
        assert get_user_by_email(db, data["email"]) is None


def test_login_returns_token_that_authenticates(client, signup_data):
    data = signup_data()
    user, headers = _register(client, data)

    response = client.get("/api/users/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["id"] == user["id"]
    assert response.json()["full_name"] == data["full_name"]


@pytest.mark.parametrize("field", ["email", "password"])
def test_invalid_credentials_are_rejected(client, signup_data, field):
    data = signup_data()
    client.post("/api/auth/signup", json=data)
    attempt = {"email": data["email"], "password": data["password"]}
    attempt[field] = (
        "nobody@example.com" if field == "email" else "wrong-password"
    )

    response = client.post("/api/auth/login", json=attempt)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_missing_and_malformed_tokens_are_rejected(client):
    assert client.get("/api/users/me").status_code == 401
    headers = {"Authorization": "Bearer not-a-token"}
    assert client.get("/api/users/me", headers=headers).status_code == 401


@pytest.mark.parametrize("problem", ["expired", "wrong_secret", "no_expiry"])
def test_bad_tokens_are_rejected(client, signup_data, problem):
    user, _ = _register(client, signup_data())
    now = datetime.now(timezone.utc)
    claims = {"sub": user["id"], "iat": now, "exp": now + timedelta(minutes=5)}
    key = get_settings().jwt_key()
    if problem == "expired":
        claims["exp"] = now - timedelta(minutes=1)
    elif problem == "wrong_secret":
        key = "another-secret-" + "y" * 48
    else:
        del claims["exp"]
    token = jwt.encode(claims, key, algorithm="HS256")

    response = client.get(
        "/api/users/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401


def test_token_for_unknown_user_is_rejected(client):
    token = create_access_token(uuid.uuid4())
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/users/me", headers=headers).status_code == 401


def test_inactive_user_is_rejected(client, signup_data, session_factory):
    data = signup_data()
    _, headers = _register(client, data)
    with session_factory() as db:
        get_user_by_email(db, data["email"]).is_active = False
        db.commit()

    assert client.get("/api/users/me", headers=headers).status_code == 401
    login = client.post(
        "/api/auth/login",
        json={"email": data["email"], "password": data["password"]},
    )
    assert login.status_code == 401


def test_profile_update_is_saved(client, signup_data):
    data = signup_data()
    _, headers = _register(client, data)
    changes = _profile(data, diet="jain", allergens=[], default_budget=900)

    response = client.put("/api/users/me", json=changes, headers=headers)

    assert response.status_code == 200
    saved = client.get("/api/users/me", headers=headers).json()
    assert (saved["diet"], saved["allergens"], saved["default_budget"]) == (
        "jain",
        [],
        900,
    )


def test_users_can_only_change_their_own_profile(client, signup_data):
    data_a, data_b = signup_data(), signup_data(full_name="User B")
    user_a, headers_a = _register(client, data_a)
    user_b, headers_b = _register(client, data_b)

    attack = _profile(data_a, full_name="Changed", user_id=user_b["id"])
    assert client.put("/api/users/me", json=attack, headers=headers_a).status_code == 422

    valid = _profile(data_a, full_name="Changed")
    assert client.put("/api/users/me", json=valid, headers=headers_a).status_code == 200

    me_b = client.get("/api/users/me", headers=headers_b).json()
    assert me_b["id"] == user_b["id"] != user_a["id"]
    assert me_b["full_name"] == "User B"


@pytest.mark.parametrize(
    "changes",
    [
        {"diet": "keto"},
        {"default_budget": -1},
        {"default_budget": "500"},
        {"address": "   "},
        {"allergens": [""]},
    ],
)
def test_invalid_profile_values_are_rejected(client, signup_data, changes):
    response = client.post("/api/auth/signup", json=signup_data(**changes))
    assert response.status_code == 422

    data = signup_data()
    _, headers = _register(client, data)
    update = client.put(
        "/api/users/me", json=_profile(data, **changes), headers=headers
    )
    assert update.status_code == 422


def test_validation_errors_do_not_echo_the_password(client, signup_data):
    response = client.post("/api/auth/signup", json=signup_data(password="s3cret!"))

    assert response.status_code == 422
    assert "s3cret!" not in response.text