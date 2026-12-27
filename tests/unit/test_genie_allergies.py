"""Noticing allergies in chat: better to ask once too often than to miss one."""

from types import SimpleNamespace

import pytest

from app.core.allergens import CANONICAL_ALLERGENS
from app.services.eligibility import block_reasons
from genie.allergies import SUPPORTED, detect
from genie.approval import read_reply


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I am allergic to peanuts", ["peanut"]),
        ("mujhe moongphali se allergy hai", ["peanut"]),
        ("I'm lactose intolerant", ["dairy"]),
        ("I have a nut allergy", ["peanut", "tree_nut"]),
        ("kaju allergy hai", ["tree_nut"]),
        ("I can't eat eggs", ["egg"]),
        ("seafood allergy", ["shellfish", "fish"]),
        ("peanuts make me sick", ["peanut"]),
        ("prawn se reaction hota hai", ["shellfish"]),
        ("मुझे मूंगफली से एलर्जी है", ["peanut"]),
        ("I'm not allergic to dairy but I am allergic to soy", ["dairy", "soy"]),
    ],
)
def test_statements_are_noticed(text, expected):
    mention = detect(text)
    assert mention.allergens == expected and not mention.retracted


@pytest.mark.parametrize(
    "text",
    ["add one egg roll", "show me peanut chaat", "no onion please", "what is your allergy policy?"],
)
def test_ordinary_requests_are_left_alone(text):
    mention = detect(text)
    assert not (mention.allergens or mention.unsupported or mention.unnamed)


def test_unnamed_and_unsupported_allergies():
    assert detect("I have an allergy").unnamed
    assert detect("peanut", awaiting_name=True).allergens == ["peanut"]
    assert detect("I am allergic to sesame").unsupported == ["sesame"]


@pytest.mark.parametrize("text", ["I am not allergic to peanuts", "peanut allergy nahi hai"])
def test_retraction(text):
    assert detect(text).retracted


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("yes", "yes"),
        ("save it", "yes"),
        ("haan save karo", "yes"),
        ("no", "no"),
        ("dont save", "no"),
        ("save mat karo", "no"),
        ("maybe", "unclear"),
        ("add paneer", "unclear"),
    ],
)
def test_consent_reply(text, answer):
    assert read_reply(text, "allergy") == answer


def test_genie_and_the_backend_support_the_same_allergens():
    assert sorted(SUPPORTED) == sorted(CANONICAL_ALLERGENS)
    challenge = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
    assert challenge <= set(CANONICAL_ALLERGENS)


@pytest.mark.parametrize("allergen", CANONICAL_ALLERGENS)
def test_every_supported_allergen_is_detected_and_blocked(allergen):
    said = allergen.replace("_", " ")
    assert detect(f"I am allergic to {said}").allergens == [allergen]
    dish = SimpleNamespace(veg_type="veg", allergens=[allergen], unknown_allergens=[])
    codes = [r.code for r in block_reasons(dish, "veg", [allergen])]
    assert codes == ["ALLERGEN_LISTED"]


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("I am allergic to sesame", "sesame"),
        ("I am allergic to ajinomoto", "ajinomoto"),
        ("I am allergic to peanuts and buckwheat", "buckwheat"),
        ("I have a lupin allergy", "lupin"),
        ("mujhe jackfruit se allergy hai", "jackfruit"),
    ],
)
def test_unsupported_allergies_are_never_dropped(text, word):
    assert word in detect(text).unsupported


@pytest.mark.parametrize(
    "text",
    [
        "chinese food, I am allergic to soy",
        "I am allergic to soy, please suggest chinese food",
        "I have a soy allergy and want biryani",
    ],
)
def test_the_request_is_not_mistaken_for_an_allergy(text):
    mention = detect(text)
    assert mention.allergens == ["soy"] and not mention.unsupported


def test_a_dish_asked_for_alongside_is_not_an_allergy():
    assert detect("peanut allergy hai, paneer dikhao").allergens == ["peanut"]
    assert detect("I am allergic to eggs, show me paneer").allergens == ["egg"]
    listed = detect("I am allergic to peanuts, eggs and milk").allergens
    assert set(listed) == {"peanut", "egg", "dairy"}