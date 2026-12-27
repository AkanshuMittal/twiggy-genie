import asyncio
import logging
import re
import uuid
from datetime import datetime
from typing import Annotated, Any, TypedDict

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from genie import allergies, allergy_flow, grounding, views
from genie.allergies import label
from genie.approval import is_hinglish, read_reply
from genie.mcp_client import ToolOutcome
from genie.prompts import system_prompt

logger = logging.getLogger("genie")

MAX_MODEL_STEPS = 8  # per user message
HISTORY_TURNS = 6  # user messages of history sent to the model
CART_TOOLS = {"add_to_cart"}
HIDDEN_FROM_MODEL = {"place_order"}
_WANTS_FOOD = re.compile(r"\b(add|order|daal|dal do|mangwa|manga)", re.I)
_FROM = re.compile(r"\b(from|se)\b", re.I)
_ASKS_FOR_ID = re.compile(r"\b(dish|restaurant)[ _-]?ids?\b", re.I)


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    pending: dict | None  # a question waiting for yes or no
    orders: list[str]  # order IDs of this conversation, newest last
    hinglish: bool
    steps: int
    done: bool
    seen: list  # dishes read from menus and the cart in this chat
    empty_search: bool  # this turn searched and found nothing


def _emit(event: str, **data: Any) -> None:
    get_stream_writer()({"type": event, **data})


def _say(text: str) -> dict:
    """A reply written by code."""
    _emit("token", text=text)
    return {"messages": [AIMessage(text)]}


async def _use_tool(session, name: str, arguments: dict, call_id: str) -> ToolOutcome:
    _emit("tool", id=call_id, name=name, arguments=arguments, status="running")
    try:
        outcome = await session.call(name, arguments)
    except Exception as error:  # network or server trouble
        logger.warning("tool %s failed: %s", name, type(error).__name__)
        outcome = ToolOutcome(False, None, "UNREACHABLE", "The food service did not respond.")
    _emit(
        "tool",
        id=call_id,
        name=name,
        arguments=arguments,
        status="done" if outcome.ok else "failed",
        summary=views.summary(name, outcome),
    )
    return outcome


def _history(messages: list[AnyMessage]) -> list[AnyMessage]:
    """The last few user turns, with older tool results shortened."""
    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if not starts:
        return messages
    kept = messages[starts[-HISTORY_TURNS:][0] :]
    current = max(i for i, m in enumerate(kept) if isinstance(m, HumanMessage))
    return [
        ToolMessage(str(m.content)[:700], tool_call_id=m.tool_call_id)
        if isinstance(m, ToolMessage) and i < current
        else m
        for i, m in enumerate(kept)
    ]


async def gate(state: State, config: RunnableConfig) -> dict:
    """Answer a pending yes/no question in code. Anything else goes to the model."""
    pending = state.get("pending")
    text = str(state["messages"][-1].content)
    hinglish = is_hinglish(text, state.get("hinglish", False))
    base = {
        "hinglish": hinglish,
        "steps": 0,
        "done": False,
        "pending": None,
        "empty_search": False,
    }
    options = config.get("configurable", {})
    held: set[str] = options["held"]
    profile = options["profile"]
    saved = profile.get("allergens") or []
    held.difference_update(saved)  # saved elsewhere, e.g. in the profile form

    mention = allergies.detect(text, awaiting_name=allergy_flow.UNNAMED in held)
    if mention.retracted and held:
        allergy_flow.apply(held, saved, mention)
        message = (
            "Theek hai, wo allergy note hata di. Saved profile nahi badli."
            if hinglish
            else "Okay, I have dropped that. Your saved profile is unchanged."
        )
        if held:
            message += "\n\n" + allergy_flow.blocked(held, hinglish)
        return {**base, **_say(message), "done": True}
    if not mention.retracted:
        new = allergy_flow.apply(held, saved, mention)
        others = bool(mention.unsupported) or mention.unnamed
        if new or others:  # ask before anything else; any older preview lapses
            ask_to_save = (
                {"kind": "allergy", "id": str(uuid.uuid4()), "allergens": new}
                if new
                else None
            )
            _emit("pending", pending=ask_to_save)
            message = allergy_flow.question(held, new, hinglish)
            return {**base, **_say(message), "pending": ask_to_save, "done": True}

    if not pending:
        if note := grounding.refusal(text, saved, hinglish):
            _emit("token", text=note + "\n\n")
        return base

    if button := options.get("approve_id"):
        # A button approves only the exact preview it was shown with.
        reply = "yes" if button == pending["id"] else "unclear"
    else:
        reply = read_reply(text, pending["kind"])
    if reply == "unclear":
        return base  # the question lapses; a new preview is needed to order

    if pending["kind"] == "allergy" and reply == "yes":
        return {**base, **await _save_allergies(options, held, pending, hinglish), "done": True}
    if reply == "no":
        if pending["kind"] == "allergy":
            message = (
                "Theek hai, save nahi kiya. "
                if hinglish
                else "Okay, I have not saved it. "
            ) + allergy_flow.blocked(held, hinglish)
        elif pending["kind"] == "cancel":
            message = (
                "Theek hai, order cancel nahi kiya."
                if hinglish
                else "Okay, I have not cancelled the order."
            )
        else:
            message = (
                "Theek hai, order place nahi kiya. Cart waisa hi hai."
                if hinglish
                else "Okay, nothing was ordered. Your cart is unchanged."
            )
        return {**base, **_say(message), "done": True}

    session = options["session"]
    if pending["kind"] == "cancel":
        outcome = await _use_tool(
            session, "cancel_order", {"order_id": pending["id"]}, f"cancel-{pending['id']}"
        )
        if not outcome.ok:
            return {**base, **_say(views.error_message(outcome, hinglish)), "done": True}
        message = "Aapka order cancel ho gaya." if hinglish else "Your order is cancelled."
        _emit("order", order=outcome.data)
        return {**base, **_say(message), "done": True}

    if held:
        return {**base, **_say(allergy_flow.blocked(held, hinglish)), "done": True}

    if pending["high_value"] and not pending["asked_twice"]:
        message = (
            f"Ye ₹{pending['total']} ka bada order hai (₹2,000 se upar). "
            "Ek baar aur confirm karo: place kar doon? (haan / nahi)"
            if hinglish
            else f"This is a large order of ₹{pending['total']} (above ₹2,000). "
            "Please confirm once more: place it? (yes / no)"
        )
        again = {**pending, "asked_twice": True}
        _emit("pending", pending=again)
        return {**base, **_say(message), "pending": again, "done": True}

    arguments = {
        "confirmation_id": pending["id"],
        "idempotency_key": pending["id"],  # a retry can never order twice
        "acknowledge_high_value": pending["high_value"],
    }
    outcome = await _use_tool(session, "place_order", arguments, f"place-{pending['id']}")
    if outcome.code == "UNREACHABLE":
        outcome = await _use_tool(session, "place_order", arguments, f"retry-{pending['id']}")
    if not outcome.ok:
        if outcome.code == "UNREACHABLE":
            _emit("pending", pending=pending)
            message = (
                "Server se jawab nahi aaya. 'haan' dobara bolo, order do baar nahi banega."
                if hinglish
                else "The server did not answer. Say yes again; it cannot order twice."
            )
            return {**base, **_say(message), "pending": pending, "done": True}
        hint = (
            " Naya preview chahiye toh 'preview' bolo."
            if hinglish
            else " Say 'preview' for a fresh one."
        )
        return {**base, **_say(views.error_message(outcome, hinglish) + hint), "done": True}

    order = outcome.data
    _emit("order", order=order)
    message = (
        f"🎉 Order place ho gaya! Total ₹{order['total']}, ETA ~{order['eta_minutes']} min.\n\n"
        f"Order ID: `{order['order_id']}`"
        if hinglish
        else f"🎉 Order placed! Total ₹{order['total']}, ETA about {order['eta_minutes']} min."
        f"\n\nOrder ID: `{order['order_id']}`"
    )
    orders = [*state.get("orders", []), order["order_id"]]
    return {**base, **_say(message), "orders": orders, "done": True}


async def _save_allergies(options: dict, held: set[str], pending: dict, hinglish: bool) -> dict:
    """Runs only after the user's own yes."""
    session, codes = options["session"], pending["allergens"]
    try:
        profile = await session.add_allergens(codes)
    except Exception as error:
        logger.warning("saving allergies failed: %s", type(error).__name__)
        _emit("pending", pending=pending)
        message = (
            "Save nahi ho paya. 'haan' dobara bolo. "
            if hinglish
            else "I could not save it. Say yes to try again. "
        ) + allergy_flow.blocked(held, hinglish)
        return {**_say(message), "pending": pending}

    held.difference_update(codes)
    options["profile"] = profile
    _emit("profile", profile=profile)
    names = ", ".join(label(c) for c in codes)
    message = (
        f"Save ho gaya: **{names}**. Ab backend har dish ko iske liye check karega. "
        "Batao kya order karna hai?"
        if hinglish
        else f"Saved: **{names}**. The server now checks every dish for it. "
        "What would you like to order?"
    )
    cart = await session.call("view_cart", {})
    unsafe = [i["name"] for i in cart.data["items"] if not i["allowed"]] if cart.ok else []
    if unsafe:
        message += (
            f"\n\n⚠️ Cart mein ye aapke liye safe nahi hai, hata do: {', '.join(unsafe)}"
            if hinglish
            else f"\n\n⚠️ Not safe for you, please remove from the cart: {', '.join(unsafe)}"
        )
    if held:
        message += "\n\n" + allergy_flow.blocked(held, hinglish)
    return _say(message)


def _adds_food(name: str, arguments: dict) -> bool:
    if name == "preview_order":
        return True
    return name == "add_to_cart" and str(arguments.get("quantity")) != "0"


async def _stream_model(llm, messages, checked: grounding.ReplyFilter, hold: bool) -> AIMessage:
    """Stream one model reply, passing checked lines to the screen as they arrive.

    With `hold`, nothing is shown until the whole reply has arrived.
    """
    for attempt in (1, 2):
        total = None
        try:
            async for chunk in llm.astream(messages):
                total = chunk if total is None else total + chunk
                if isinstance(chunk.content, str) and chunk.content:
                    if (text := checked.feed(chunk.content)) and not hold:
                        _emit("token", text=text)
            if total is None:
                raise RuntimeError("empty reply")
            rest = checked.finish()
            if rest and not hold:
                _emit("token", text=rest)
            return AIMessage(content=checked.text, tool_calls=total.tool_calls)
        except Exception as error:
            said_something = bool(checked.text) and not hold
            rate_limited = getattr(error, "status_code", None) in (413, 429)
            logger.warning("model call failed: %s", type(error).__name__)
            if attempt == 2 or said_something or rate_limited:
                raise
            await asyncio.sleep(1)
    raise AssertionError("unreachable")


async def _named_restaurant(session, asked: str) -> str:
    """The model cannot search by name and guesses the cuisine, so code looks it up."""
    if not _FROM.search(asked):
        return ""
    try:
        found = await session.call("search_restaurants", {})
    except Exception:
        return ""
    for r in found.data if found.ok else []:
        if views.named(r, asked):
            return (
                f"\nRESTAURANT THE USER NAMED: {r['name']} (restaurant_id {r['restaurant_id']}, "
                f"{r['cuisine']}). It is open in their city. Call get_menu with this id. "
                "Do not say it is unavailable."
            )
    return ""


async def agent(state: State, config: RunnableConfig) -> dict:
    options = config.get("configurable", {})
    hinglish = state["hinglish"]
    if state["steps"] >= MAX_MODEL_STEPS:
        message = (
            "Isme zyada steps lag rahe hain. Thoda aur clearly batao kya chahiye?"
            if hinglish
            else "This is taking too many steps. Could you tell me more precisely what you want?"
        )
        return _say(message)

    try:
        cart = await options["session"].call("view_cart", {})
        cart_line = views.cart_text(cart.data if cart.ok else None)
        in_cart = grounding.from_cart(cart.data) if cart.ok else []
    except Exception:
        in_cart = []
        cart_line = views.cart_text(None)
    prompt = system_prompt(options["profile"], cart_line, options["now"], hinglish)
    if options["held"]:
        prompt += (
            f"\nUNSAVED ALLERGY: {allergy_flow.names(options['held'])}. The server cannot "
            "check it yet. Never call a dish safe for it. Adding food and ordering are blocked."
        )
    asked = str(next(m for m in reversed(state["messages"]) if isinstance(m, HumanMessage)).content)
    if grounding.refusal(asked, options["profile"].get("allergens") or [], hinglish):
        prompt += (
            "\nThe app has ALREADY told the user why that dish is refused. Do not repeat it; "
            "search and offer safe alternatives."
        )
    if state.get("orders"):
        prompt += f"\nORDERS PLACED IN THIS CHAT (newest last): {', '.join(state['orders'])}"

    asked_now = str(
        next(m for m in reversed(state["messages"]) if isinstance(m, HumanMessage)).content
    )
    seen = [*state.get("seen", []), *in_cart]
    empty = state.get("empty_search", False)
    # An add or order request is held back until we know the model did not ask for an ID.
    hold = empty or (state["steps"] == 0 and bool(_WANTS_FOOD.search(asked_now)))
    prompt += await _named_restaurant(options["session"], asked_now)
    messages = [SystemMessage(prompt), *_history(state["messages"])]
    try:
        reply = await _stream_model(
            options["llm"], messages, grounding.ReplyFilter(seen, hinglish), hold
        )
        if hold and not reply.tool_calls and _ASKS_FOR_ID.search(str(reply.content)):
            fix = SystemMessage(
                "Do not ask for any ID. Call search_restaurants, then get_menu, and do "
                "what the user asked."
            )
            reply = await _stream_model(
                options["llm"], [*messages, fix], grounding.ReplyFilter(seen, hinglish), hold
            )
    except Exception as error:
        busy = getattr(error, "status_code", None) in (413, 429)
        if hinglish:
            message = (
                "AI abhi busy hai (rate limit). Ek minute baad try karo."
                if busy
                else "AI service se jawab nahi aaya. Dobara try karo."
            )
        else:
            message = (
                "The AI is rate limited right now. Please try again in a minute."
                if busy
                else "I could not reach the AI service. Please try again."
            )
        return _say(message + (" Cart safe hai." if hinglish else " Your cart is safe."))
    if not reply.content and not reply.tool_calls:  # e.g. a malformed tool call
        return _say(
            "Samajh nahi aaya, ek baar phir batao?"
            if hinglish
            else "I did not get that. Could you say it again?"
        )
    if hold:
        text = str(reply.content)
        city = options["profile"].get("city", "your city")
        if not reply.tool_calls and _ASKS_FOR_ID.search(text):
            text = (
                "Menu se dish dhoondh nahi paya. Ek baar phir bolo, main dobara check karta hoon."
                if hinglish
                else "I could not look that up just now. Please say it once more."
            )
        elif empty and not reply.tool_calls:
            if note := grounding.nothing_found(text, city, hinglish):
                text = f"{note} {text}"
        if text:
            _emit("token", text=text)
        reply = AIMessage(content=text, tool_calls=reply.tool_calls)
    return {"messages": [reply], "steps": state["steps"] + 1}


async def tools(state: State, config: RunnableConfig) -> dict:
    session = config.get("configurable", {})["session"]
    results, pending = [], state.get("pending")
    seen = list(state.get("seen", []))
    empty = state.get("empty_search", False)
    request = state["messages"][-1]
    assert isinstance(request, AIMessage)  # only a model reply leads here
    asked = str(next(m for m in reversed(state["messages"]) if isinstance(m, HumanMessage)).content)
    for call in request.tool_calls:
        name, arguments, call_id = call["name"], call["args"], call["id"] or ""
        if name in HIDDEN_FROM_MODEL:
            content = "Not allowed. Call preview_order; the app places after the user says yes."
        elif (held := config.get("configurable", {})["held"]) and _adds_food(name, arguments):
            _emit(
                "tool",
                id=call_id,
                name=name,
                arguments=arguments,
                status="failed",
                summary="Blocked: an allergy you mentioned is not saved yet",
            )
            content = (
                f"BLOCKED: unsaved allergy ({allergy_flow.names(held)}). Tell the user to "
                "save it to their profile, or to say they are not allergic."
            )
        elif name == "cancel_order":
            # Ask first: look the order up, then wait for the user's yes.
            outcome = await _use_tool(session, "track_order", arguments, call_id)
            if outcome.ok:
                pending = {"kind": "cancel", "id": outcome.data["order_id"], "order": outcome.data}
                content = "The app is now asking the user to confirm the cancellation."
            else:
                content = views.for_model(name, outcome)
        else:
            outcome = await _use_tool(session, name, arguments, call_id)
            content = views.for_model(name, outcome, asked)
            if name == "search_restaurants" and outcome.ok:
                empty = not outcome.data
            if name == "get_menu" and outcome.ok:
                seen += [d for d in grounding.from_menu(outcome.data) if d not in seen]
                empty = False
            if name in CART_TOOLS and outcome.ok:
                pending = None  # an older preview no longer matches
                _emit("cart", cart=outcome.data)
            if name == "preview_order" and outcome.ok:
                pending = order_pending(outcome.data)
        results.append(ToolMessage(content, tool_call_id=call_id))
    return {
        "messages": results,
        "pending": pending,
        "seen": seen[-300:],
        "empty_search": empty,
    }


async def ask(state: State) -> dict:
    pending = state["pending"]
    assert pending is not None
    _emit("pending", pending=pending)
    if pending["kind"] == "order":
        return _say(views.preview_message(pending["preview"], state["hinglish"]))
    total = pending["order"]["total"]
    return _say(
        f"₹{total} wala order cancel kar doon? (haan / nahi)"
        if state["hinglish"]
        else f"Cancel the ₹{total} order? (yes / no)"
    )


def _after_agent(state: State) -> str:
    last = state["messages"][-1]
    return "tools" if getattr(last, "tool_calls", None) else END


def build_graph(checkpointer):
    graph = StateGraph(State)
    graph.add_node("gate", gate)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_node("ask", ask)
    graph.add_edge(START, "gate")
    graph.add_conditional_edges("gate", lambda s: END if s["done"] else "agent", [END, "agent"])
    graph.add_conditional_edges("agent", _after_agent, ["tools", END])
    graph.add_conditional_edges(
        "tools", lambda s: "ask" if s.get("pending") else "agent", ["ask", "agent"]
    )
    graph.add_edge("ask", END)
    return graph.compile(checkpointer=checkpointer)


class GenieAgent:
    """One per browser session: it owns that user's conversation memory."""

    def __init__(self, llm, checkpointer=None):
        self._llm = llm
        # Allergies mentioned but not saved. Kept for this session only, across
        # chats, so that "New chat" cannot lift the block.
        self.held: set[str] = set()
        self.graph = build_graph(checkpointer or InMemorySaver())

    @staticmethod
    def _thread(thread_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": thread_id}}

    async def stream(
        self,
        session,
        thread_id: str,
        text: str,
        profile: dict,
        now: datetime,
        approve_id: str | None = None,
    ):
        """Run one user message and yield events: token, tool, pending, cart, order."""
        model_tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in await session.tools()
            if t.name not in HIDDEN_FROM_MODEL
        ]
        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
                "session": session,
                "llm": self._llm.bind_tools(model_tools),
                "profile": profile,
                "now": now,
                "approve_id": approve_id,
                "held": self.held,
            },
            "recursion_limit": 40,
        }
        inputs: Any = {"messages": [HumanMessage(text)]}
        async for event in self.graph.astream(inputs, config, stream_mode="custom"):
            yield event

    def pending(self, thread_id: str) -> dict | None:
        return self.graph.get_state(self._thread(thread_id)).values.get("pending")

    def set_pending(self, thread_id: str, pending: dict | None) -> None:
        """For the cart panel: an edit there outdates a preview."""
        self.graph.update_state(self._thread(thread_id), {"pending": pending}, as_node="ask")

    def offer_preview(self, thread_id: str, preview: dict, hinglish: bool) -> str:
        """A preview made with the cart panel button, asked about like any other."""
        message = views.preview_message(preview, hinglish)
        update = {
            "messages": [AIMessage(message)],
            "pending": order_pending(preview),
            "hinglish": hinglish,
        }
        self.graph.update_state(self._thread(thread_id), update, as_node="ask")
        return message

    def carry_orders(self, thread_id: str, order_ids: list[str]) -> None:
        """A new chat still knows which orders were placed in this session."""
        self.graph.update_state(self._thread(thread_id), {"orders": order_ids}, as_node="ask")


def order_pending(preview: dict) -> dict:
    return {
        "kind": "order",
        "id": preview["confirmation_id"],
        "total": preview["total"],
        "high_value": preview["requires_extra_approval"],
        "asked_twice": False,
        "preview": preview,
    }