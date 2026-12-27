import re

_STRONG_YES = {
    "yes", "yeah", "yep", "haan", "haa", "han", "confirm", "confirmed", "bilkul",
    "pakka", "हाँ", "हां",
}
_YES_PHRASES = (
    "go ahead", "place order", "place the order", "place it", "kar do", "kardo",
    "kar de", "order kar", "theek hai", "thik hai", "thik h", "cancel it", "cancel kar",
)
_YES_WORDS = _STRONG_YES | {
    "ok", "okay", "sure", "please", "pls", "plz", "the", "order", "place", "it", "go",
    "ahead", "kar", "do", "de", "kardo", "karo", "theek", "thik", "h", "hai", "ji", "now",
    "my", "cancel", "done",
}
_NO = {"no", "nope", "nahi", "nahin", "nai", "mat", "stop", "ruko", "ruk", "not", "dont", "नहीं"}
_NO_WORDS = _NO | {
    "please", "pls", "thanks", "thank", "you", "order", "place", "it", "the", "kar", "karo",
    "do", "na", "abhi", "now", "cancel", "jao", "rehne", "rahne", "dont", "want", "to",
}


def _words(text: str) -> list[str]:
    cleaned = text.lower().replace("'", "").replace("’", "")
    return re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", cleaned)


_SAVE_FILLER = {"save", "it", "to", "my", "profile", "mein", "me", "karo", "please"}


def read_reply(text: str, kind: str = "order") -> str:
    """'yes', 'no' or 'unclear' for the pending order or cancellation."""
    words = _words(text)
    if not words or len(words) > 8 or "?" in text:
        return "unclear"
    if kind == "allergy" and "save" in words:
        # "save it" is a yes; "dont save" or "save mat karo" is a no.
        rest = [w for w in words if w not in _SAVE_FILLER]
        if not rest:
            return "yes"
        words = rest
    if any(w in _NO for w in words) or " ".join(words) in ("rehne do", "rahne do", "cancel"):
        # "cancel" answers an order question with no, a cancel question with yes
        if " ".join(words) == "cancel" and kind == "cancel":
            return "yes"
        return "no" if all(w in _NO_WORDS for w in words) else "unclear"
    if kind == "order" and "cancel" in words:
        return "no" if all(w in _NO_WORDS | _YES_WORDS for w in words) else "unclear"
    if not all(w in _YES_WORDS for w in words):
        return "unclear"  # "yes but add a coke" is an edit, not an approval
    joined = " ".join(words)
    if any(w in _STRONG_YES for w in words) or any(p in joined for p in _YES_PHRASES):
        return "yes"
    return "unclear"


_HINGLISH = {
    "mujhe", "chahiye", "hai", "kar", "karo", "kardo", "mera", "meri", "kahan", "nahi",
    "haan", "isko", "aur", "kuch", "wala", "wali", "andar", "ke", "ka", "ki", "se",
    "dikhao", "batao", "mangwa", "hata", "bhai", "kya", "khana", "teekha", "thoda",
}


def is_hinglish(text: str, previous: bool = False) -> bool:
    words = _words(text)
    if any("\u0900" <= c <= "\u097f" for c in text) or sum(w in _HINGLISH for w in words) >= 1:
        return True
    return previous if len(words) <= 2 else False  # "yes", "2" keep the language