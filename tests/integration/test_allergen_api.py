from app.services.user_service import get_user_by_email

PROFILE_KEYS = ("full_name", "address", "city", "diet", "allergens", "default_budget")


def _headers(client, data) -> dict:
    response = client.post(
        "/api/auth/login",
        json={"email": data["email"], "password": data["password"]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _profile(data, **changes) -> dict:
    return {key: data[key] for key in PROFILE_KEYS} | changes


def test_signup_stores_canonical_values(client, signup_data, session_factory):
    data = signup_data(allergens=[" Peanuts ", "groundnut", "SOYA", "Fish"])

    response = client.post("/api/auth/signup", json=data)

    assert response.status_code == 201, response.text
    assert response.json()["allergens"] == ["peanut", "soy", "fish"]
    with session_factory() as db:
        user = get_user_by_email(db, data["email"])
        assert user.profile.allergens == ["peanut", "soy", "fish"]


def test_signup_with_one_invalid_value_creates_no_user(
    client, signup_data, session_factory
):
    data = signup_data(allergens=["peanut", "chicken"])

    response = client.post("/api/auth/signup", json=data)

    assert response.status_code == 422
    assert "chicken" in response.json()["detail"][0]["msg"]
    with session_factory() as db:
        assert get_user_by_email(db, data["email"]) is None


def test_profile_update_normalises_values(client, signup_data):
    data = signup_data()
    assert client.post("/api/auth/signup", json=data).status_code == 201
    headers = _headers(client, data)

    response = client.put(
        "/api/users/me",
        json=_profile(data, allergens=["Prawns", "prawn", "Tree_Nut"]),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["allergens"] == ["shellfish", "tree_nut"]


def test_rejected_update_keeps_previous_allergies(client, signup_data):
    data = signup_data(allergens=["egg", "fish"])
    assert client.post("/api/auth/signup", json=data).status_code == 201
    headers = _headers(client, data)

    response = client.put(
        "/api/users/me",
        json=_profile(data, allergens=["dairy", "moongfali"]),
        headers=headers,
    )

    assert response.status_code == 422
    saved = client.get("/api/users/me", headers=headers).json()
    assert saved["allergens"] == ["egg", "fish"]


def test_previously_stored_unsupported_value_is_not_dropped(
    client, signup_data, session_factory
):
    data = signup_data()
    assert client.post("/api/auth/signup", json=data).status_code == 201
    with session_factory() as db:
        get_user_by_email(db, data["email"]).profile.allergens = ["sesame"]
        db.commit()

    response = client.get("/api/users/me", headers=_headers(client, data))

    assert response.status_code == 200
    assert response.json()["allergens"] == ["sesame"]