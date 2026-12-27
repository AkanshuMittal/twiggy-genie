"""Noticing allergies in chat. This is code, not the model.

It errs towards caution: a doubtful statement pauses ordering until the user
decides. Nothing is saved here; saving needs the user's explicit yes.
"""

import re
from dataclasses import dataclass, field

_WORDS = {
    "dairy": r"dairy|milk|lactose|cheese|paneer|butter|ghee|curd|dahi|doodh",
    "gluten": r"gluten|wheat|gehu|gehun|maida|celiac|coeliac",
    "soy": r"soy|soya",
    "peanut": r"peanuts?|groundnuts?|moong ?phali|mung ?fali",
    "tree_nut": r"tree[ -]?nuts?|cashews?|kaju|almonds?|badam|walnuts?|akhrot|pistas?|pistachios?",
    "egg": r"eggs?|anda|ande|andey",
    "shellfish": r"shellfish|prawns?|shrimps?|crabs?|lobsters?|jheenga|jhinga",
    "fish": r"fish|machli|machhli",
}
_HINDI = {
    "dairy": ("दूध", "पनीर"),
    "gluten": ("गेहूं", "गेहूँ"),
    "peanut": ("मूंगफली",),
    "tree_nut": ("काजू", "बादाम", "अखरोट"),
    "egg": ("अंडा", "अंडे"),
    "fish": ("मछली",),
}
# Common allergies the food data cannot check. Anything else named after
# "allergic to" or before "allergy" is caught by _objects below.
_UNSUPPORTED = (
    r"sesame|til|mustard|sarson|mushrooms?|brinjal|chocolate|onion|garlic|coconut|corn|"
    r"strawberr(?:y|ies)|kiwi|banana"
)
_STATEMENT = re.compile(r"\b(allerg(?:y|ic|ies)|allergi|intoleran(?:t|ce)|celiac|coeliac)\b|एलर्जी")
_CANT_EAT = re.compile(
    r"\b(cant|cannot|can not) (eat|have|take|digest)\b|\bsuit nahi\b|\breaction\b|"
    r"\bmakes? me (sick|ill)\b"
)
_RETRACT = re.compile(
    r"\b(not|no longer|isnt) (allergic|intolerant)\b|\bno (\w+ )?allerg(y|ies)\b|"
    r"\b(allergy|allergic) (nahi|nahin|nai)\b|\ballergy नहीं\b|एलर्जी नहीं"
)
_FIRST_PERSON = re.compile(r"\b(i|im|my|we|our|mujhe|muje|meri|mera|hume|hamein)\b|मुझे")


_OBJECT_AFTER = re.compile(r"\b(?:allergic|allergy|intolerant|intolerance) (?:to|of) (.+)")
_OBJECT_BEFORE = re.compile(r"(\w+)(?: se| ki| ka)? (?:allergy|allergi|intolerant|intolerance)\b")
# Where the list of allergies ends and the request begins.
_LIST_END = re.compile(
    r"[.!?;]|\b(but|so|please|pls|want|need|order|add|get|show|suggest|find|give|can|i|under|"
    r"food|chinese|north|south|indian|lekin|magar|chahiye|dikhao|mangwa|batao)\b"
)
_NOT_AN_ALLERGEN = frozenset(
    """a an the my your our their this that these those it its is am are was be been me we
    you he she they i im have has had got having get gets developed some any all no not of
    with to for from and also both too very really severe serious bad mild strong known
    food foods item items dish dishes product products something anything things skin
    about info information details policy check mention because due which what there
    hai hain ho hoon hu se ki ka ko koi mujhe muje meri mera hume kuch bhi aur isse usse
    do does tell please allergy allergic wali wala wale waali waala""".split()
)


def _objects(text: str) -> list[str]:
    """Words the user named as what they are allergic to, known to us or not."""
    phrases = []
    for match in _OBJECT_AFTER.finditer(text):
        listed = _LIST_END.split(match.group(1), maxsplit=1)[0]
        phrases += re.split(r",|&|\+|\band\b|\baur\b|\bor\b", listed)
    phrases += _OBJECT_BEFORE.findall(text)
    return phrases


def _unsupported(text: str) -> list[str]:
    found = re.findall(rf"\b(?:{_UNSUPPORTED})\b", text)
    for phrase in _objects(text):
        words = [w for w in re.findall(r"[a-z]+", phrase) if w not in _NOT_AN_ALLERGEN]
        item = " ".join(words)
        if words and len(words) <= 2 and not _codes(item) and item not in found:
            # "kiwi" may already be listed as part of "kiwi fruit".
            if not any(word in found for word in words):
                found.append(item)
    return found


SUPPORTED = tuple(_WORDS)


@dataclass
class Mention:
    allergens: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    unnamed: bool = False  # "I have an allergy", without saying to what
    retracted: bool = False  # "I am not allergic ..."


_CLAUSE = re.compile(r"[,.;!?]|\b(?:but|lekin|magar)\b")
_REQUEST = re.compile(r"\b(show|suggest|order|want|get|add|find|dikhao|dikha|chahiye|mangwa|batao)\b")


def _without_requests(text: str) -> str:
    """Drop "show me paneer" from "I am allergic to nuts, show me paneer"."""
    return ", ".join(
        clause
        for clause in _CLAUSE.split(text)
        if _STATEMENT.search(clause) or not _REQUEST.search(clause)
    )


def _codes(text: str) -> list[str]:
    """The supported allergens named in the text."""
    text = re.sub(r"\bpeanut butter\b", "peanut", text)
    found = [
        code
        for code, pattern in _WORDS.items()
        if re.search(rf"\b(?:{pattern})\b", text)
        or any(word in text for word in _HINDI.get(code, ()))
    ]
    if re.search(r"\bseafood\b", text):
        found += [c for c in ("shellfish", "fish") if c not in found]
    # A plain "nut allergy" covers both kinds.
    without = re.sub(rf"\b(?:{_WORDS['peanut']}|{_WORDS['tree_nut']})\b", " ", text)
    if re.search(r"\bnuts?\b", without):
        found += [c for c in ("peanut", "tree_nut") if c not in found]
    return found


def detect(message: str, awaiting_name: bool = False) -> Mention:
    """What this message says about allergies. awaiting_name: we just asked which."""
    text = message.lower().replace("'", "").replace("’", "")
    remainder, retractions = _RETRACT.subn(" ", text)
    if retractions and not _STATEMENT.search(remainder):
        return Mention(_codes(text), _unsupported(text), retracted=True)

    stated = bool(_STATEMENT.search(text))
    allergens = _codes(_without_requests(text) if stated else text)
    unsupported = _unsupported(text) if stated or awaiting_name else []
    if not stated:
        unsupported += [w for w in re.findall(rf"\b(?:{_UNSUPPORTED})\b", text) if w not in unsupported]
    if stated:
        if allergens or unsupported:
            return Mention(allergens, unsupported)
        asking = text.rstrip().endswith("?") and not _FIRST_PERSON.search(text)
        return Mention(unnamed=not asking)
    short_answer = awaiting_name and len(text.split()) <= 4
    if (allergens or unsupported) and (_CANT_EAT.search(text) or short_answer):
        return Mention(allergens, unsupported)
    return Mention()


def label(code: str) -> str:
    return code.removeprefix("other:").replace("_", " ")