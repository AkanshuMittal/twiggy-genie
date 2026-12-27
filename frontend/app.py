"""Twiggy Genie web app.  Run:  streamlit run frontend/app.py"""

import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

import ui  # noqa: E402
from genie import allergy_flow, api_client, views  # noqa: E402
from genie.agent import GenieAgent  # noqa: E402
from genie.config import GenieSettings, build_llm  # noqa: E402
from genie.mcp_client import ToolOutcome, call_tool  # noqa: E402
from genie.runner import Turn  # noqa: E402

CITIES = ["Delhi", "Mumbai", "Bengaluru", "Hyderabad", "Chennai", "Pune"]
ALLERGENS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish", "fish"]
DIETS = ["veg", "nonveg", "eggetarian", "jain"]
AVATARS = {"user": "🙂", "assistant": "🧞"}

st.set_page_config(page_title="Twiggy Genie", page_icon="🧞", layout="wide")
ui.style()
settings = GenieSettings()
state = st.session_state  # server side: the token never reaches the browser


def pretty(value: str) -> str:
    return "Non-veg" if value == "nonveg" else value.replace("_", " ").title()


def now() -> datetime:
    try:
        return datetime.now(ZoneInfo(st.context.timezone or "Asia/Kolkata"))
    except Exception:
        return datetime.now(ZoneInfo("Asia/Kolkata"))


# ---------------------------------------------------------------- session actions


def sign_in(token: str) -> None:
    profile = api_client.me(settings.api_url, token)
    state.clear()
    state.token, state.profile = token, profile
    state.messages, state.orders = [], {}
    state.thread = f"{profile['id']}:{uuid.uuid4().hex}"
    state.cart, state.pending, state.turn = None, None, None


def sign_out() -> None:
    state.clear()


def agent() -> GenieAgent:
    if "agent" not in state:
        state.agent = GenieAgent(build_llm(settings))
    return state.agent


def new_chat() -> None:
    state.thread = f"{state.profile['id']}:{uuid.uuid4().hex}"
    state.messages, state.pending = [], None
    if state.orders:
        agent().carry_orders(state.thread, list(state.orders))


def start_turn(text: str, approve_id: str | None = None) -> None:
    text = (text or "").strip()[:600]
    if not text or state.turn:
        return
    state.messages.append({"role": "user", "content": text})
    state.pending = None
    profile = {**state.profile}
    state.turn = Turn(
        agent(), settings.api_url, state.token, state.thread, text, profile, now(), approve_id
    )


def on_chat_input() -> None:
    start_turn(state.chat_box)


def tool(name: str, arguments: dict | None = None) -> ToolOutcome:
    try:
        return call_tool(settings.api_url, state.token, name, arguments)
    except Exception:
        return ToolOutcome(False, None, "UNREACHABLE", "Cannot reach the food service.")


def refresh_cart() -> None:
    outcome = tool("view_cart")
    state.cart = outcome.data if outcome.ok else None


def set_quantity(dish_id: str, quantity: int) -> None:
    outcome = tool("add_to_cart", {"dish_id": dish_id, "quantity": quantity})
    if not outcome.ok:
        st.toast(outcome.message, icon="⚠️")
        return
    state.cart, state.pending = outcome.data, None
    agent().set_pending(state.thread, None)


def save_held_allergies() -> None:
    """The banner button: the click is the user's consent."""
    held = agent().held
    codes = [c for c in held if c in ALLERGENS]
    try:
        current = api_client.me(settings.api_url, state.token)
        fields = ("full_name", "address", "city", "diet", "default_budget")
        data = {name: current[name] for name in fields}
        data["allergens"] = sorted({*current["allergens"], *codes})
        state.profile = api_client.update_me(settings.api_url, state.token, data)
    except api_client.ApiError as error:
        st.toast(str(error), icon="⚠️")
        return
    held.difference_update(codes)
    state.pending = None
    agent().set_pending(state.thread, None)
    state.cart_stale = True
    st.toast("Saved to your profile", icon="✅")


def not_allergic() -> None:
    agent().held.clear()
    state.pending = None
    agent().set_pending(state.thread, None)


def allergy_banner(busy: bool) -> None:
    held = agent().held
    held.difference_update(state.profile["allergens"])
    if not held:
        return
    with st.container(border=True):
        st.warning(
            f"Not saved yet: **{allergy_flow.names(held)}**. Adding food and ordering are "
            "paused.",
            icon="⚠️",
        )
        left, right = st.columns(2)
        if any(c in ALLERGENS for c in held):
            left.button(
                "Save to my profile",
                on_click=save_held_allergies,
                disabled=busy,
                width="stretch",
            )
        right.button("I am not allergic", on_click=not_allergic, disabled=busy, width="stretch")


def preview_from_panel() -> None:
    outcome = tool("preview_order")
    if not outcome.ok:
        st.toast(outcome.message, icon="⚠️")
        return
    message = agent().offer_preview(state.thread, outcome.data, False)
    state.messages.append({"role": "assistant", "content": message})
    state.pending = agent().pending(state.thread)


def status_line(order: dict) -> str:
    status = order["status"].replace("_", " ").title()
    return f"Order #{order['order_id'][:8]} · ₹{order['total']} · **{status}**"


def note(text: str) -> None:
    """A line in the chat, so a sidebar action is visible on the main screen."""
    state.messages.append({"role": "assistant", "content": text})


def track(order_id: str) -> None:
    outcome = tool("track_order", {"order_id": order_id})
    if outcome.ok:
        state.orders[order_id] = outcome.data
        note(f"📦 {status_line(outcome.data)}")
    else:
        note(f"⚠️ {outcome.message}")


def ask_cancel(order_id: str | None) -> None:
    state.cancel_ask = order_id


def cancel(order_id: str) -> None:
    state.cancel_ask = None
    outcome = tool("cancel_order", {"order_id": order_id})
    if outcome.ok:
        state.orders[order_id] = outcome.data
        note(f"✅ Your order is cancelled. {status_line(outcome.data)}")
    else:
        note(f"⚠️ {outcome.message}")


# ---------------------------------------------------------------- sign-in screen


def try_sign_in(get_token) -> None:
    try:
        with st.spinner("Getting things ready… the first visit can take up to a minute"):
            sign_in(get_token())
    except api_client.ApiError as error:
        st.error(str(error))
    else:
        st.rerun()


def sign_in_screen() -> None:
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        ui.brand()
        ui.hero("Your food genie", "Make a wish. Get it delivered.")
        st.markdown(
            "**🥗 Respects your diet and allergies**  \n"
            "**💸 Keeps an eye on your budget**  \n"
            "**🔒 Orders only after you say yes**"
        )
    with right, st.container(border=True, key="auth"):
        demo, login, signup = st.tabs(["⚡ Quick demo", "Log in", "Sign up"])
        with demo, st.form("demo", border=False):
            city = st.selectbox("City", CITIES)
            diet = st.selectbox("Diet", DIETS, format_func=pretty)
            allergies = st.multiselect("Allergies", ALLERGENS, format_func=pretty)
            budget = st.number_input("Budget per order (₹)", 100, 10000, 500, 50)
            if st.form_submit_button("Start ordering", type="primary", width="stretch"):
                try_sign_in(
                    lambda: api_client.demo_token(
                        settings.api_url, diet, allergies, city, int(budget)
                    )
                )
        with login, st.form("login", border=False):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Log in", type="primary", width="stretch"):
                try_sign_in(lambda: api_client.login(settings.api_url, email, password))
        with signup, st.form("signup", border=False):
            data = {
                "full_name": st.text_input("Name"),
                "email": st.text_input("Email", key="new_email"),
                "password": st.text_input(
                    "Password (8+ characters)", type="password", key="new_password"
                ),
                "address": st.text_input("Delivery address"),
                "city": st.selectbox("City", CITIES, key="new_city"),
                "diet": st.selectbox("Diet", DIETS, format_func=pretty, key="new_diet"),
                "allergens": st.multiselect(
                    "Allergies", ALLERGENS, format_func=pretty, key="new_allergens"
                ),
                "default_budget": int(
                    st.number_input("Budget (₹)", 100, 10000, 500, 50, key="new_budget")
                ),
            }
            if st.form_submit_button("Create account", type="primary", width="stretch"):
                try_sign_in(lambda: api_client.signup(settings.api_url, data))


# ---------------------------------------------------------------- sidebar


def sidebar(busy: bool) -> None:
    with st.sidebar:
        ui.brand()
        st.button(
            "New chat",
            icon=":material/add_comment:",
            type="primary",
            width="stretch",
            on_click=new_chat,
            disabled=busy,
        )
        ui.profile_card(state.profile)
        with st.expander("Diet, allergies and profile", icon=":material/tune:"):
            profile_form(busy)
        st.markdown("##### 📦 Your orders")
        if not state.orders:
            st.caption("Orders placed in this session appear here.")
        for order_id, order in reversed(list(state.orders.items())[-5:]):
            with st.container(border=True):
                status = order["status"].replace("_", " ").title()
                st.markdown(f"**₹{order['total']}** · {status}")
                st.caption(f"#{order_id[:8]} · ETA ~{order['eta_minutes']} min at order time")
                left, right = st.columns(2)
                left.button(
                    "Track",
                    key=f"track-{order_id}",
                    width="stretch",
                    on_click=track,
                    args=(order_id,),
                    disabled=busy,
                )
                if order["status"] in ("PLACED", "ACCEPTED"):
                    right.button(
                        "Cancel",
                        key=f"ask-cancel-{order_id}",
                        width="stretch",
                        on_click=ask_cancel,
                        args=(order_id,),
                        disabled=busy,
                    )
                    if state.get("cancel_ask") == order_id:
                        st.markdown("**Cancel this order?**")
                        yes, no = st.columns(2)
                        yes.button(
                            "Yes, cancel",
                            key=f"cancel-{order_id}",
                            type="primary",
                            width="stretch",
                            on_click=cancel,
                            args=(order_id,),
                            disabled=busy,
                        )
                        no.button(
                            "Keep it",
                            key=f"keep-{order_id}",
                            width="stretch",
                            on_click=ask_cancel,
                            args=(None,),
                        )
        st.divider()
        st.button(
            "Log out", icon=":material/logout:", width="stretch", on_click=sign_out
        )


def profile_form(busy: bool) -> None:
    profile = state.profile
    with st.form("edit_profile", border=False):
        city = st.selectbox("City", CITIES, index=CITIES.index(profile["city"]))
        diet = st.selectbox(
            "Diet", DIETS, index=DIETS.index(profile["diet"]), format_func=pretty
        )
        allergies = st.multiselect(
            "Allergies", ALLERGENS, default=profile["allergens"], format_func=pretty
        )
        budget = st.number_input(
            "Budget (₹)", 100, 1_000_000, max(100, profile.get("default_budget") or 500), 50
        )
        if st.form_submit_button("Save", width="stretch", disabled=busy):
            fields = ("full_name", "address")
            data = {key: profile[key] for key in fields}
            data |= {
                "city": city,
                "diet": diet,
                "allergens": allergies,
                "default_budget": int(budget),
            }
            try:
                state.profile = api_client.update_me(settings.api_url, state.token, data)
            except api_client.ApiError as error:
                st.error(str(error))
            else:
                agent().set_pending(state.thread, None)
                state.pending = None
                refresh_cart()
                st.rerun()


# ---------------------------------------------------------------- cart panel


def cart_panel(busy: bool) -> None:
    with st.container(border=True, key="cart"):
        cart = state.cart
        if cart is None:
            st.html('<div class="tg-h">🛒 Your cart</div>')
            st.caption("The cart could not be loaded.")
            st.button("Retry", on_click=refresh_cart, disabled=busy)
            return
        count = sum(item["quantity"] for item in cart["items"])
        st.html(f'<div class="tg-h">🛒 Your cart · {count}</div>')
        if not cart["items"]:
            ui.empty_cart()
            return
        st.caption(f"From **{cart['restaurant_name']}**")
        for item in cart["items"]:
            name, minus, qty, plus = st.columns(
                [6, 1.6, 0.9, 1.6], vertical_alignment="center"
            )
            name.markdown(f"**{item['name']}**  \n₹{item['unit_price']} × {item['quantity']}")
            for column, sign, change in ((minus, "remove", -1), (plus, "add", 1)):
                column.button(
                    "",
                    icon=f":material/{sign}:",
                    key=f"{sign}-{item['item_id']}",
                    help="One less (removes at zero)" if change < 0 else "One more",
                    on_click=set_quantity,
                    args=(item["dish_id"], item["quantity"] + change),
                    disabled=busy or (change > 0 and bool(agent().held)),
                    width="stretch",
                )
            qty.markdown(f"**{item['quantity']}**")
            if not item["allowed"]:
                ui.warn(item["blocked_reason"] or "This dish is no longer allowed for you.")

        preview = (state.pending or {}).get("preview")
        html = ui.row("Subtotal", f"₹{cart['subtotal']}")
        if preview:
            html += ui.row("Delivery fee", f"₹{preview['delivery_fee']}")
            html += ui.row("Total", f"₹{preview['total']}", total=True)
        else:
            html += ui.row("Delivery fee & total", "shown in preview")
        st.html(html)
        budget = state.profile.get("default_budget")
        if budget and cart["subtotal"] > budget:
            ui.warn(f"Food alone is above your ₹{budget} budget.")
        if not preview:
            st.button(
                "Preview order",
                type="primary",
                width="stretch",
                icon=":material/receipt_long:",
                on_click=preview_from_panel,
                disabled=busy or bool(agent().held),
            )


# ---------------------------------------------------------------- chat


def welcome() -> None:
    hour = now().hour
    if 5 <= hour < 11:
        greeting, idea = "Good morning", "Suggest a light breakfast"
    elif 11 <= hour < 16:
        greeting, idea = "Good afternoon", "Suggest a filling lunch"
    elif 16 <= hour < 19:
        greeting, idea = "Good evening", "Some evening snacks please"
    elif 19 <= hour < 23:
        greeting, idea = "Good evening", "What is good for dinner?"
    else:
        greeting, idea = "Late night cravings", "Something for a late night bite"
    first = (state.profile.get("full_name") or "").split(" ")[0]
    if first.lower() in ("", "eval", "evaluator", "evaluation", "guest", "demo"):
        first = "foodie"
    ui.hero(f"{greeting}, {first}", "What are you craving?")
    ideas = [
        f"🍽️ {idea}",
        "🌶️ Mujhe ₹300 ke andar spicy khana chahiye",
        "⚡ Something that arrives within 30 minutes",
        "⭐ Show me top rated places near me",
    ]
    with st.container(key="suggest"):
        columns = st.columns(2)
        for index, text in enumerate(ideas):
            columns[index % 2].button(
                text,
                key=f"idea{index}",
                width="stretch",
                on_click=start_turn,
                args=(text.split(" ", 1)[1],),
            )


def show_message(message: dict, has_card: bool = False) -> None:
    with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
        if message.get("steps"):
            label = f"{len(message['steps'])} tool step(s)"
            with st.expander(label, icon=":material/construction:"):
                st.html(ui.steps_html(message["steps"]))
        content = message["content"].replace("![", "[")  # never load remote images
        if has_card:  # the card below already lists the items and asks
            content = (
                "Preview neeche hai. Check karke confirm karo (ya 'haan' likho)."
                if "haan / nahi" in content
                else "Please check the preview below, then confirm (or type yes)."
            )
        st.markdown(content)


def preview_card() -> None:
    pending = state.pending
    with st.container(border=True, key="preview"):
        if pending["kind"] == "allergy":
            st.markdown(f"#### Save this allergy: {allergy_flow.names(pending['allergens'])}?")
            yes, yes_text = "Yes, save to my profile", "Yes, save it"
        elif pending["kind"] == "cancel":
            st.markdown(f"#### Cancel the ₹{pending['order']['total']} order?")
            yes, yes_text = "Yes, cancel it", "Yes, cancel it"
        else:
            preview = pending["preview"]
            st.markdown("#### 🧾 Order preview")
            html = "".join(
                ui.row(f"{i['name']} × {i['quantity']}", f"₹{i['line_total']}")
                for i in preview["items"] or []
            )
            html += ui.row("Delivery fee", f"₹{preview['delivery_fee']}")
            html += ui.row("Total", f"₹{preview['total']}", total=True)
            st.html(html)
            st.caption(
                f"📍 {preview['delivery_address']} · ETA ~{preview['eta_minutes']} min · "
                "preview valid for 5 minutes"
            )
            if preview["over_budget"]:
                ui.warn(f"Above your ₹{preview['budget_limit']} budget.")
            if pending["high_value"]:
                ui.warn("Large order: above ₹2,000. It needs a second confirmation.")
            yes = "Confirm again: place it" if pending["asked_twice"] else "Confirm order"
            yes_text = "Yes, place the order"
        left, right = st.columns([2, 1])
        left.button(
            yes,
            type="primary",
            width="stretch",
            on_click=start_turn,
            args=(yes_text, pending["id"]),
        )
        right.button("Not now", width="stretch", on_click=start_turn, args=("No",))


def stream_turn(cart_slot) -> None:
    turn = state.turn
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        status_slot, text_slot = st.empty(), st.empty()

        def draw_steps(state_name: Literal["running", "complete"]) -> None:
            steps = list(turn.steps.values())
            if not steps:
                return
            label = "Genie is working…" if state_name == "running" else "Done"
            with status_slot.status(label, state=state_name, expanded=True):
                st.html(ui.steps_html(steps))

        draw_steps("running")
        if not turn.text:
            text_slot.markdown("_Thinking…_")
        else:
            text_slot.markdown(turn.text + " ▌")
        for event in turn.events():
            if event["type"] == "token":
                text_slot.markdown(turn.text.replace("![", "[") + " ▌")
            elif event["type"] == "tool":
                draw_steps("running")
            elif event["type"] == "cart":
                state.cart = event["cart"]
                with cart_slot.container():
                    st.info("Cart updated", icon="🛒")
                    st.html(
                        "".join(
                            ui.row(f"{i['name']} × {i['quantity']}", f"₹{i['line_total']}")
                            for i in state.cart["items"]
                        )
                        + ui.row("Subtotal", f"₹{state.cart['subtotal']}", total=True)
                    )
            elif event["type"] == "profile":
                state.profile = event["profile"]
            elif event["type"] == "order":
                order = event["order"]
                state.orders[order["order_id"]] = order

    steps = list(turn.steps.values())
    content = turn.text or turn.error or "I have nothing to add."
    if turn.error and turn.text:
        content += f"\n\n⚠️ {turn.error}"
    state.messages.append({"role": "assistant", "content": content, "steps": steps})
    state.turn = None
    state.pending = agent().pending(state.thread)
    state.cart_stale = True
    if turn.error:
        check_login()
    st.rerun()


def check_login() -> None:
    try:
        api_client.me(settings.api_url, state.token)
    except api_client.ApiError as error:
        if error.status == 401:
            sign_out()
            st.session_state.notice = "Your session expired. Please sign in again."
            st.rerun()


def main_screen() -> None:
    try:
        agent()
    except RuntimeError as error:
        st.error(str(error))
        st.stop()
    busy = state.turn is not None
    if not busy and (state.cart is None or state.pop("cart_stale", False)):
        refresh_cart()
    sidebar(busy)
    allergy_banner(busy)
    chat, side = st.columns([2.1, 1], gap="large")
    with side:
        cart_slot = st.empty()
        with cart_slot.container():
            cart_panel(busy)
    st.chat_input(
        "Ask in English or Hinglish…",
        key="chat_box",
        on_submit=on_chat_input,
        disabled=busy,
        max_chars=600,
    )
    with chat:
        if not state.messages:
            welcome()
        card = not busy and (state.pending or {}).get("kind") == "order"
        for index, message in enumerate(state.messages):
            last = index == len(state.messages) - 1
            show_message(message, card and last and message["role"] == "assistant")
        if busy:
            stream_turn(cart_slot)
        elif state.pending:
            preview_card()


if "token" in state:
    main_screen()
else:
    if notice := state.pop("notice", None):
        st.warning(notice)
    sign_in_screen()