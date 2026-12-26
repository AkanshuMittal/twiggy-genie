from html import escape

import streamlit as st

CSS = """
<style>
.block-container {padding-top: 2.2rem; padding-bottom: 7rem; max-width: 1240px;}
h1, h2, h3 {letter-spacing: -0.02em;}
.tg-brand {display:flex; gap:.65rem; align-items:center; margin:-.4rem 0 1rem;}
.tg-logo {width:42px; height:42px; border-radius:14px; display:grid; place-items:center;
  font-size:1.35rem; background:linear-gradient(135deg,#FF8A3D,#E8450C);
  box-shadow:0 8px 20px -8px #E8590C;}
.tg-name {font-weight:800; font-size:1.2rem; line-height:1.1;}
.tg-sub {font-size:.74rem; opacity:.65;}
.tg-profile {border:1px solid #4E3159; background:#3B2047; border-radius:16px; padding:.85rem;}
.tg-profile b {font-size:.98rem;}
.tg-muted {opacity:.65; font-size:.8rem;}
.tg-chip {display:inline-block; font-size:.72rem; font-weight:600; padding:.14rem .55rem;
  border-radius:99px; margin:.3rem .25rem 0 0; background:#ffffff1a;}
.tg-chip.diet {background:#1F7A4D; color:#fff;}
.tg-chip.alg {background:#8A2F3B; color:#fff;}
.tg-hero {border-radius:24px; padding:2rem 2rem 1.7rem; color:#fff; margin-bottom:1rem;
  background:radial-gradient(120% 140% at 100% 0%, #FF9A4D 0%, #E8590C 40%, #5B1E4E 100%);}
.tg-hero h1 {color:#fff; margin:0 0 .4rem; font-size:2rem; padding:0;}
.tg-hero p {margin:0; opacity:.92;}
.tg-kicker {font-size:.8rem; font-weight:700; opacity:.85; margin-bottom:.35rem;}
.st-key-suggest button {min-height:4.6rem; justify-content:flex-start; text-align:left;
  background:#fff; transition:transform .15s, box-shadow .15s;}
.st-key-suggest button:hover {transform:translateY(-2px); box-shadow:0 10px 24px -14px #E8590C;}
[data-testid="stChatMessage"] {background:#fff; border:1px solid #F3E3D7; border-radius:18px;
  padding:.8rem 1rem; box-shadow:0 2px 10px -8px #5B1E4E66;}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]),
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"])
  {background:#FFF0E3; border-color:#FADCC4;}
.st-key-cart, .st-key-preview {background:#fff; border-radius:20px;}
.st-key-preview {border:2px solid #E8590C !important;}
@media (min-width: 900px) {
  [data-testid="stColumn"]:has(.st-key-cart) {position:sticky; top:3.5rem; align-self:flex-start;}
}
.tg-h {font-weight:800; font-size:1.08rem;}
.tg-row {display:flex; justify-content:space-between; gap:.8rem; padding:.18rem 0;
  font-size:.9rem;}
.tg-row.total {border-top:1px dashed #E5C9B5; margin-top:.4rem; padding-top:.55rem;
  font-weight:800; font-size:1.08rem;}
.tg-warn {background:#FFF3D6; border:1px solid #F0CD77; color:#6B4A00; border-radius:12px;
  padding:.5rem .7rem; font-size:.82rem; margin:.5rem 0;}
.tg-empty {text-align:center; padding:1.4rem .5rem; font-size:.88rem; color:#8A7368;}
.tg-empty span {display:block; font-size:2.4rem; margin-bottom:.4rem;}
.tg-step {font-size:.86rem; padding:.12rem 0;}
.tg-step small {color:#8A7368;}
</style>
"""


def style() -> None:
    st.html(CSS)


def brand() -> None:
    st.html(
        '<div class="tg-brand"><div class="tg-logo">🧞</div><div>'
        '<div class="tg-name">Twiggy Genie</div>'
        '<div class="tg-sub">Bolo, kya khaoge?</div></div></div>'
    )


def profile_card(profile: dict) -> None:
    allergens = profile.get("allergens") or []
    chips = f'<span class="tg-chip diet">{escape(str(profile["diet"]).title())}</span>'
    chips += "".join(
        f'<span class="tg-chip alg">No {escape(a.replace("_", " "))}</span>' for a in allergens
    ) or '<span class="tg-chip">No allergies declared</span>'
    budget = profile.get("default_budget")
    money = f" · budget ₹{budget}" if budget else ""
    st.html(
        f'<div class="tg-profile"><b>{escape(profile.get("full_name") or "Guest")}</b>'
        f'<div class="tg-muted">📍 {escape(profile.get("city", ""))}{money}</div>{chips}</div>'
    )


def hero(greeting: str, line: str) -> None:
    st.html(
        f'<div class="tg-hero"><div class="tg-kicker">🧞 {escape(greeting)}</div>'
        f"<h1>{escape(line)}</h1><p>Type in English or Hinglish. I search, fill your cart and "
        "ask before ordering anything.</p></div>"
    )


def row(label: str, value: str, total: bool = False) -> str:
    kind = "tg-row total" if total else "tg-row"
    return f'<div class="{kind}"><span>{escape(label)}</span><span>{escape(value)}</span></div>'


def warn(text: str) -> None:
    st.html(f'<div class="tg-warn">{escape(text)}</div>')


def empty_cart() -> None:
    st.html(
        '<div class="tg-empty"><span>🛒</span>Your cart is empty.<br>'
        "Ask the Genie for something tasty.</div>"
    )


_TOOL_LABELS = {
    "search_restaurants": "Searching restaurants",
    "get_menu": "Reading the menu",
    "add_to_cart": "Updating your cart",
    "view_cart": "Checking your cart",
    "preview_order": "Preparing the preview",
    "place_order": "Placing your order",
    "track_order": "Tracking the order",
    "cancel_order": "Cancelling the order",
}
_ICONS = {"running": "⏳", "done": "✅", "failed": "⚠️"}
_FILTERS = ("cuisine", "veg", "max_price", "min_rating", "max_eta_minutes", "quantity")


def steps_html(steps: list[dict]) -> str:
    """The tool trace: names, a few plain filters and results. No IDs or tokens."""
    lines = []
    for step in steps:
        label = _TOOL_LABELS.get(step["name"], step["name"])
        filters = ", ".join(
            f"{k.replace('_', ' ')}: {v}"
            for k, v in step.get("arguments", {}).items()
            if k in _FILTERS and v is not None
        )
        detail = step.get("summary") or "running…"
        extra = f" <small>({escape(filters)})</small>" if filters else ""
        lines.append(
            f'<div class="tg-step">{_ICONS[step["status"]]} <b>{escape(str(label))}</b>{extra}'
            f" — {escape(str(detail))} <small>{escape(step['name'])}</small></div>"
        )
    return "".join(lines)