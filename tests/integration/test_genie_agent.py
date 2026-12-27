"""The agent against the real MCP server over HTTP, with a scripted model."""

import asyncio
import socket
import threading
import time
from datetime import datetime

import httpx
import pytest
import uvicorn
from langchain_core.messages import AIMessageChunk, SystemMessage

from app.db.session import get_db
from app.main import app
from app.models import Order
from genie.agent import GenieAgent
from genie.mcp_client import GenieSession, call_tool
from genie.runner import Turn
from tests.integration.test_order_preview_api import shop  # noqa: F401 (fixture)

NOW = datetime(2026, 12, 26, 21, 0)
# The tests share one rolled-back connection, so the server and the test take turns.
DB_TURN = threading.Lock()


class ScriptedModel:
    """Plays back replies. A reply is text, or (tool name, arguments)."""

    def __init__(self):
        self.script, self.seen, self.tool_names = [], [], []

    def bind_tools(self, tools):
        self.tool_names = [t["function"]["name"] for t in tools]
        return self

    async def astream(self, messages):
        self.seen.append(messages)
        reply = self.script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            for word in reply.split():
                yield AIMessageChunk(content=word + " ")
            return
        name, args = reply
        yield AIMessageChunk(
            content="",
            tool_calls=[{"name": name, "args": args, "id": f"call-{len(self.seen)}"}],
        )


@pytest.fixture
def server(session_factory):
    def override():
        with DB_TURN, session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    web = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    for _ in range(200):
        if web.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    web.should_exit = True
    thread.join(10)
    app.dependency_overrides.clear()


class Chat:
    def __init__(self, url, **profile):
        self.url = url
        self.profile = {"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500, **profile}
        self.token = httpx.post(f"{url}/api/eval/token", json=self.profile).json()["token"]
        self.model = ScriptedModel()
        self.agent = GenieAgent(self.model)

    def say(self, text, *script, thread="t1", approve_id=None):
        self.model.script = list(script)

        async def run():
            async with GenieSession(self.url, self.token) as session:
                profile = {**self.profile, "default_budget": self.profile["budget"]}
                return [
                    e
                    async for e in self.agent.stream(
                        session, thread, text, profile, NOW, approve_id
                    )
                ]

        events = asyncio.run(run())
        assert not self.model.script, "the agent stopped early"
        self.tools = [
            (e["name"], e["status"]) for e in events
            if e["type"] == "tool" and e["status"] != "running"
        ]
        return "".join(e["text"] for e in events if e["type"] == "token")

    def cart(self):
        return call_tool(self.url, self.token, "view_cart").data


def orders(session_factory) -> int:
    with DB_TURN, session_factory() as db:
        return db.query(Order).count()


def add(dish, quantity):
    return ("add_to_cart", {"dish_id": dish, "quantity": quantity})


def test_order_only_after_an_explicit_yes(server, shop, session_factory):  # noqa: F811
    chat = Chat(server)
    before = orders(session_factory)
    reply = chat.say("order one paneer", add(shop["paneer"], 1), ("preview_order", {}))
    assert "Shall I place this order?" in reply and "₹220" in reply
    assert "place_order" not in chat.model.tool_names
    assert orders(session_factory) == before

    reply = chat.say("yes")  # no model call: code places it
    assert "Order placed" in reply and chat.tools == [("place_order", "done")]
    assert orders(session_factory) == before + 1

    chat.say("yes", "There is nothing waiting for a yes.")  # not placed twice
    assert orders(session_factory) == before + 1


def test_multi_turn_edits_use_the_real_cart(server, shop):  # noqa: F811
    chat = Chat(server)
    chat.say("add paneer", add(shop["paneer"], 1), "Added.")
    chat.say("make it two", add(shop["paneer"], 2), "Now two.")
    prompt = chat.model.seen[-2][0]
    assert isinstance(prompt, SystemMessage) and f"dish_id {shop['paneer']}" in prompt.content
    chat.say("swap it for naan", add(shop["naan"], 2), add(shop["paneer"], 0), "Swapped.")
    assert [(i["dish_id"], i["quantity"]) for i in chat.cart()["items"]] == [(shop["naan"], 2)]


@pytest.mark.parametrize("answer", ["no", "yes but add a naan", "hmm"])
def test_anything_but_yes_places_nothing(server, shop, session_factory, answer):  # noqa: F811
    chat = Chat(server)
    before = orders(session_factory)
    chat.say("order paneer", add(shop["paneer"], 1), ("preview_order", {}))
    chat.say(answer, *([] if answer == "no" else ["Okay."]))
    chat.say("yes", "Which order do you mean?")  # the old question has lapsed
    assert orders(session_factory) == before


def test_the_model_cannot_place_an_order(server, shop, session_factory):  # noqa: F811
    chat = Chat(server)
    before = orders(session_factory)
    chat.say("order", ("place_order", {"confirmation_id": "x"}), "I cannot.")
    assert orders(session_factory) == before


def test_large_orders_need_two_yeses(server, shop, session_factory):  # noqa: F811
    chat = Chat(server, budget=5000)
    before = orders(session_factory)
    chat.say("11 paneer", add(shop["paneer"], 11), ("preview_order", {}))
    reply = chat.say("haan")
    assert "Ek baar aur" in reply and orders(session_factory) == before
    assert "Order place ho gaya" in chat.say("haan")
    assert orders(session_factory) == before + 1


def test_confirm_button_and_cancel_after_yes(server, shop):  # noqa: F811
    chat = Chat(server)
    chat.say("order paneer", add(shop["paneer"], 1), ("preview_order", {}))
    pending = chat.agent.pending("t1")
    reply = chat.say("Confirm order", approve_id=pending["id"])
    order_id = reply.split("`")[1]

    reply = chat.say("cancel my last order", ("cancel_order", {"order_id": order_id}))
    assert "Cancel the ₹220 order?" in reply
    status = call_tool(server, chat.token, "track_order", {"order_id": order_id}).data["status"]
    assert status == "PLACED"
    assert "cancelled" in chat.say("yes")


def test_diet_and_allergy_rules_reach_the_user(server, shop):  # noqa: F811
    chat = Chat(server, allergens=["dairy"])
    chat.say("paneer please", add(shop["paneer"], 1), "Not safe for you.")
    assert chat.tools == [("add_to_cart", "failed")]
    assert "DISH_NOT_ALLOWED" in str(chat.model.seen[-1][-1].content)
    assert chat.cart()["items"] == []


def test_threads_and_users_are_isolated(server, shop):  # noqa: F811
    first, second = Chat(server), Chat(server)
    first.say("order paneer", add(shop["paneer"], 1), ("preview_order", {}))
    assert first.agent.pending("another-thread") is None
    assert second.agent.pending("t1") is None
    assert second.cart()["items"] == []
    second.say("yes", "Nothing to confirm.")
    assert "order paneer" not in str(second.model.seen) and shop["paneer"] not in str(second.model.seen)


def test_model_failure_is_reported_and_nothing_happens(server):
    chat = Chat(server)
    error = RuntimeError("secret-internal-detail")
    error.status_code = 429
    reply = chat.say("hi", error)
    assert "rate limited" in reply and "secret" not in reply


def test_cart_panel_preview_and_edit(server, shop, session_factory):  # noqa: F811
    chat = Chat(server)
    before = orders(session_factory)
    call_tool(server, chat.token, "add_to_cart", {"dish_id": shop["paneer"], "quantity": 1})
    preview = call_tool(server, chat.token, "preview_order").data
    assert "Shall I place" in chat.agent.offer_preview("t1", preview, False)
    chat.agent.set_pending("t1", None)  # the user then changed the cart
    chat.say("yes", "Nothing to confirm.")
    assert orders(session_factory) == before
    chat.agent.offer_preview("t1", preview, False)
    stale = chat.say("Confirm order", "Please preview again.", approve_id="old-button")
    assert "preview again" in stale and orders(session_factory) == before
    chat.agent.offer_preview("t1", preview, False)
    assert "Order placed" in chat.say("Confirm order", approve_id=preview["confirmation_id"])


def test_turn_streams_in_a_background_thread(server):
    chat = Chat(server)
    chat.model.script = ["Hello there friend"]
    turn = Turn(chat.agent, server, chat.token, "t1", "hi", chat.profile, NOW)
    tokens = [e["text"] for e in turn.events() if e["type"] == "token"]
    assert len(tokens) == 3 and turn.done and turn.text == "Hello there friend "


def profile_allergens(chat) -> list[str]:
    headers = {"Authorization": f"Bearer {chat.token}"}
    return httpx.get(f"{chat.url}/api/users/me", headers=headers).json()["allergens"]


def test_profile_allergy_is_enforced_without_any_chat_mention(server, shop):  # noqa: F811
    chat = Chat(server, allergens=["dairy"])
    chat.say("I am allergic to dairy, add paneer", add(shop["paneer"], 1), "Not safe.")
    assert chat.tools == [("add_to_cart", "failed")] and not chat.agent.held


def test_chat_allergy_blocks_until_saved_with_consent(server, shop):  # noqa: F811
    chat = Chat(server)
    reply = chat.say("I am allergic to dairy")  # no model call
    assert "May I save it" in reply and profile_allergens(chat) == []

    chat.say("add paneer", add(shop["paneer"], 1), "I cannot add it yet.")
    assert chat.tools == [("add_to_cart", "failed")] and chat.cart()["items"] == []
    assert profile_allergens(chat) == []  # still not saved: no consent

    chat.say("I am allergic to dairy")
    assert "Saved" in chat.say("yes") and profile_allergens(chat) == ["dairy"]
    chat.say("add paneer", add(shop["paneer"], 1), "Not safe for you.")
    assert "DISH_NOT_ALLOWED" in str(chat.model.seen[-1][-1].content)
    assert chat.cart()["items"] == []


def test_declining_saves_nothing_and_keeps_the_block(server, shop):  # noqa: F811
    chat = Chat(server)
    chat.say("mujhe dairy se allergy hai")
    assert "save nahi kiya" in chat.say("nahi")
    chat.say("add paneer", add(shop["paneer"], 1), "Blocked.", thread="new-chat")
    assert chat.cart()["items"] == [] and profile_allergens(chat) == []

    chat.say("I am not allergic to dairy")
    chat.say("add paneer", add(shop["paneer"], 1), "Added.")
    assert chat.cart()["items"] and profile_allergens(chat) == []


def test_allergy_after_a_preview_stops_that_order(server, shop, session_factory):  # noqa: F811
    chat = Chat(server)
    before = orders(session_factory)
    chat.say("order paneer", add(shop["paneer"], 1), ("preview_order", {}))
    old = chat.agent.pending("t1")["id"]
    chat.say("wait, I am allergic to dairy")
    chat.say("Confirm order", "Blocked.", approve_id=old)
    assert orders(session_factory) == before

    chat.say("I am allergic to dairy")
    reply = chat.say("save it")
    assert "please remove from the cart" in reply
    # The server itself now refuses the dish, whatever the agent does.
    outcome = call_tool(server, chat.token, "preview_order")
    assert outcome.code == "DISH_NOT_ALLOWED" and orders(session_factory) == before


def test_uncheckable_allergy_blocks_adding(server, shop):  # noqa: F811
    chat = Chat(server)
    assert "cannot check" in chat.say("I am allergic to sesame")
    chat.say("add paneer", add(shop["paneer"], 1), "Blocked.")
    assert chat.cart()["items"] == []


def test_the_user_is_never_asked_for_a_dish_id(server, shop):  # noqa: F811
    chat = Chat(server)
    reply = chat.say(
        "add paneer",
        "I need the dish ID. Could you provide it?",
        add(shop["paneer"], 1),
        "Added.",
    )
    assert "dish ID" not in reply and "Added." in reply
    assert [i["dish_id"] for i in chat.cart()["items"]] == [shop["paneer"]]


def test_a_named_restaurant_is_looked_up_for_the_model(server, shop):  # noqa: F811
    chat = Chat(server)
    chat.say("add paneer from r", "Ok")  # the test restaurant is named "r"
    assert "RESTAURANT THE USER NAMED: r (restaurant_id" in chat.model.seen[-1][0].content