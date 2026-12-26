"""The few REST calls the web app needs: sign-up, login, demo token and profile."""

import httpx


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def _message(response: httpx.Response) -> str:
    try:
        detail = response.json()["detail"]
    except Exception:
        return f"The server answered {response.status_code}."
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict):
        return detail.get("message", "Request refused.")
    return "; ".join(
        f"{e.get('loc', ['field'])[-1]}: {e.get('msg', 'invalid')}" for e in detail
    )


def _request(api_url: str, method: str, path: str, token: str = "", **kwargs) -> dict:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = httpx.request(
            method, f"{api_url}{path}", headers=headers, timeout=75, **kwargs
        )
    except httpx.HTTPError:
        raise ApiError("Cannot reach the Twiggy server. Please try again.") from None
    if response.is_error:
        raise ApiError(_message(response), response.status_code)
    return response.json()


def login(api_url: str, email: str, password: str) -> str:
    body = {"email": email, "password": password}
    return _request(api_url, "POST", "/api/auth/login", json=body)["access_token"]


def signup(api_url: str, data: dict) -> str:
    _request(api_url, "POST", "/api/auth/signup", json=data)
    return login(api_url, data["email"], data["password"])


def demo_token(api_url: str, diet: str, allergens: list, city: str, budget: int) -> str:
    body = {"diet": diet, "allergens": allergens, "city": city, "budget": budget}
    return _request(api_url, "POST", "/api/eval/token", json=body)["token"]


def me(api_url: str, token: str) -> dict:
    return _request(api_url, "GET", "/api/users/me", token)


def update_me(api_url: str, token: str, data: dict) -> dict:
    return _request(api_url, "PUT", "/api/users/me", token, json=data)