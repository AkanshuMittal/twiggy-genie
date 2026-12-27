"""The backend enforces the saved profile for every client.

call_tool uses the official MCP client over HTTP, the protocol Claude Desktop
and MCP Inspector speak. It goes nowhere near the Genie agent.
"""

import httpx

from genie.agent import GenieAgent
from genie.mcp_client import call_tool
from tests.integration.test_genie_agent import Chat, add, server  # noqa: F401 (fixture)
from tests.integration.test_order_preview_api import shop  # noqa: F401 (fixture)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def save_allergens(chat: Chat, allergens: list) -> httpx.Response:
    headers = bearer(chat.token)
    profile = httpx.get(f"{chat.url}/api/users/me", headers=headers).json()
    body = {k: profile[k] for k in ("full_name", "address", "city", "diet", "default_budget")}
    return httpx.put(
        f"{chat.url}/api/users/me", headers=headers, json={**body, "allergens": allergens}
    )


def mcp(chat: Chat, name: str, **arguments):
    return call_tool(chat.url, chat.token, name, arguments)


def test_external_client_cannot_add_a_listed_allergen(server, shop):  # noqa: F811
    chat = Chat(server, allergens=["dairy"])
    menu = mcp(chat, "get_menu", restaurant_id=shop["restaurant"]).data
    assert not any(dish["allowed"] for dish in menu["dishes"])
    assert mcp(chat, "add_to_cart", dish_id=shop["paneer"], quantity=1).code == "DISH_NOT_ALLOWED"
    response = httpx.put(
        f"{server}/api/cart/items",
        headers=bearer(chat.token),
        json={"dish_id": shop["paneer"], "quantity": 1},
    )
    assert response.status_code >= 400
    assert chat.cart()["items"] == []


def test_a_cart_and_preview_made_earlier_are_rechecked(server, shop):  # noqa: F811
    chat = Chat(server)
    assert mcp(chat, "add_to_cart", dish_id=shop["paneer"], quantity=1).ok
    preview = mcp(chat, "preview_order").data
    assert save_allergens(chat, ["dairy"]).status_code == 200

    assert mcp(chat, "preview_order").code == "DISH_NOT_ALLOWED"
    placed = mcp(chat, "place_order", confirmation_id=preview["confirmation_id"])
    assert placed.code == "DISH_NOT_ALLOWED"


def test_unsupported_allergens_are_refused_not_dropped(server):  # noqa: F811
    chat = Chat(server)
    assert save_allergens(chat, ["dairy", "sesame"]).status_code == 422
    profile = httpx.get(f"{server}/api/users/me", headers=bearer(chat.token)).json()
    assert profile["allergens"] == []
    body = {"diet": "veg", "allergens": ["sesame"], "city": "Delhi", "budget": 500}
    assert httpx.post(f"{server}/api/eval/token", json=body).status_code == 422


def test_a_consented_allergy_survives_reload_and_a_new_login(server, shop, signup_data):  # noqa: F811
    data = signup_data(diet="veg", allergens=[], city="Delhi")
    assert httpx.post(f"{server}/api/auth/signup", json=data).status_code == 201
    login = {"email": data["email"], "password": data["password"]}

    def sign_in() -> str:
        return httpx.post(f"{server}/api/auth/login", json=login).json()["access_token"]

    chat = Chat(server)
    chat.token = sign_in()
    chat.say("I am allergic to dairy")
    chat.say("yes")

    # A reload: new login, new agent, nothing left in memory.
    chat.token, chat.agent = sign_in(), GenieAgent(chat.model)
    assert not chat.agent.held
    assert mcp(chat, "add_to_cart", dish_id=shop["paneer"], quantity=1).code == "DISH_NOT_ALLOWED"


def test_known_limitation_unsaved_allergy_stays_in_one_session(server, shop):  # noqa: F811
    chat = Chat(server)
    chat.say("I am allergic to dairy")
    chat.say("no")
    chat.say("add paneer", add(shop["paneer"], 1), "Blocked.", thread="another-chat")
    assert chat.cart()["items"] == []  # same session: still blocked

    # Another client, or a reload, knows only the saved profile.
    assert GenieAgent(chat.model).held == set()
    assert mcp(chat, "add_to_cart", dish_id=shop["paneer"], quantity=1).ok