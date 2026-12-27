"""What the agent says and does about an allergy that is not in the profile yet.

While one is unsaved, the backend cannot check dishes for it, so the agent code
refuses to add food, preview or place an order.
"""

from genie.allergies import SUPPORTED, Mention, label

UNNAMED = "unnamed"


def apply(held: set[str], saved: list[str], mention: Mention) -> list[str]:
    """Update the unsaved set from one message. Returns allergens to offer to save."""
    named = [*mention.allergens, *(f"other:{word}" for word in mention.unsupported)]
    if mention.retracted:
        # Only unsaved entries can be dropped here, never the saved profile.
        for code in named or list(held):
            held.discard(code)
        held.discard(UNNAMED)
        return []
    new = [code for code in mention.allergens if code not in saved]
    if named or mention.unnamed:
        held.discard(UNNAMED)
    held.update(new)
    held.update(f"other:{word}" for word in mention.unsupported)
    if mention.unnamed:
        held.add(UNNAMED)
    return new


def names(codes) -> str:
    return ", ".join(label(c) for c in sorted(codes) if c != UNNAMED) or "an allergy"


def question(held: set[str], new: list[str], hinglish: bool) -> str:
    lines = []
    if new:
        lines.append(
            f"Aapne **{names(new)}** allergy batayi. Kya main ise aapki profile mein "
            "save kar doon? (haan / nahi)"
            if hinglish
            else f"You mentioned a **{names(new)}** allergy. May I save it to your "
            "profile? (yes / no)"
        )
    others = [c for c in held if c.startswith("other:")]
    if others:
        lines.append(
            f"**{names(others)}** ko main check nahi kar sakta, kyunki food data mein ye "
            f"jaankari nahi hai. Main sirf ye check kar sakta hoon: {names(SUPPORTED)}. "
            "Isliye ise profile mein save bhi nahi kar sakta."
            if hinglish
            else f"I cannot check for **{names(others)}**: the food data does not record it, "
            f"so I cannot save it either. I can only check: {names(SUPPORTED)}."
        )
    if UNNAMED in held:
        lines.append(
            "Kis cheez se allergy hai?" if hinglish else "What are you allergic to?"
        )
    lines.append(blocked(held, hinglish))
    return "\n\n".join(lines)


def blocked(held: set[str], hinglish: bool) -> str:
    return (
        "Tab tak main cart mein khana add ya order nahi karunga. Galti se bataya ho to "
        "likho: 'I am not allergic'."
        if hinglish
        else "Until this is settled I will not add food or order. If this is a mistake, "
        "say 'I am not allergic'."
    )