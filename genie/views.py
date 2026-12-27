"""Turning tool results into small texts: for the model, the trace and fixed replies."""

import json
import re

from genie.mcp_client import ToolOutcome


def _named(restaurant: dict, asked: str) -> bool:
    return bool(re.search(rf"\b{re.escape(restaurant['name'].lower())}\b", asked.lower()))


def for_model(name: str, outcome: ToolOutcome, asked: str = "") -> str:
    """A compact copy of a tool result, to stay inside the model's token limits."""
    if not outcome.ok:
        return json.dumps({"error": outcome.code, "message": outcome.message})
    data = outcome.data
    if name == "search_restaurants":
        keys = ("restaurant_id", "name", "cuisine", "rating", "eta_minutes")
        data = {
            "total_found": len(data),
            # The list is cut short, so a restaurant the user named goes first.
            "restaurants": [
                {k: r[k] for k in keys}
                for r in sorted(data, key=lambda r: not _named(r, asked))[:6]
            ],
        }
    elif name == "get_menu":
        allowed = [d for d in data["dishes"] if d["allowed"]]
        data = {
            "restaurant_id": data["restaurant_id"],
            "name": data["name"],
            "is_open": data["is_open"],
            "allowed_dishes": [
                [d["dish_id"], d["name"], d["price"], d["spice_level"]] for d in allowed
            ],
            "columns": ["dish_id", "name", "price", "spice_level"],
            "blocked_count": len(data["dishes"]) - len(allowed),
        }
    return json.dumps(data, ensure_ascii=False, default=str)


def cart_text(cart: dict | None) -> str:
    if cart is None:
        return "unknown (could not load)"
    if not cart["items"]:
        return "empty"
    lines = "; ".join(
        f"{i['name']} x{i['quantity']} (dish_id {i['dish_id']}, ₹{i['unit_price']} each)"
        for i in cart["items"]
    )
    return (
        f"from {cart['restaurant_name']} (restaurant_id {cart['restaurant_id']}): "
        f"{lines}. Food subtotal ₹{cart['subtotal']}."
    )


def summary(name: str, outcome: ToolOutcome) -> str:
    """One readable line for the tool trace."""
    if not outcome.ok:
        return outcome.message
    data = outcome.data
    if name == "search_restaurants":
        names = ", ".join(r["name"] for r in data[:3])
        return f"{len(data)} restaurants" + (f": {names}…" if data else "")
    if name == "get_menu":
        allowed = sum(d["allowed"] for d in data["dishes"])
        return f"{data['name']}: {allowed} of {len(data['dishes'])} dishes suit you"
    if name in ("add_to_cart", "view_cart"):
        count = sum(i["quantity"] for i in data["items"])
        return f"{count} item(s), subtotal ₹{data['subtotal']}"
    if name == "preview_order":
        return f"Total ₹{data['total']} incl. ₹{data['delivery_fee']} delivery"
    return f"{data['status'].replace('_', ' ').title()} · ₹{data['total']}"


def preview_message(preview: dict, hinglish: bool) -> str:
    """The confirmation question is written by code, so it is never missing or wrong."""
    lines = [
        f"- {i['name']} × {i['quantity']} — ₹{i['line_total']}" for i in preview["items"] or []
    ]
    lines.append(f"- Delivery fee — ₹{preview['delivery_fee']}")
    head = "Ye raha aapka order preview:" if hinglish else "Here is your order preview:"
    total = f"**Total ₹{preview['total']}** · ETA ~{preview['eta_minutes']} min"
    notes = []
    if preview["over_budget"]:
        notes.append(
            f"⚠️ Ye aapke ₹{preview['budget_limit']} budget se zyada hai."
            if hinglish
            else f"⚠️ This is over your ₹{preview['budget_limit']} budget."
        )
    if preview["requires_extra_approval"]:
        notes.append(
            "⚠️ ₹2,000 se upar hai, isliye main do baar confirm karunga."
            if hinglish
            else "⚠️ This is above ₹2,000, so I will ask you to confirm twice."
        )
    ask = (
        "Order place kar doon? (haan / nahi)"
        if hinglish
        else "Shall I place this order? (yes / no)"
    )
    return "\n\n".join([head, "\n".join(lines), total, *notes, ask])


def error_message(outcome: ToolOutcome, hinglish: bool) -> str:
    head = "Ye nahi ho paya" if hinglish else "That did not work"
    return f"{head}: {outcome.message}"