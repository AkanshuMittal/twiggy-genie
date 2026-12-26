"""The yes/no reader decides whether money is spent, so it errs towards "unclear"."""

import pytest

from genie.approval import is_hinglish, read_reply


@pytest.mark.parametrize(
    "text",
    ["yes", "Yes, place the order", "haan", "haan kar do", "theek hai", "thik hai",
     "kar do", "go ahead", "confirm", "हाँ"],
)
def test_clear_yes(text):
    assert read_reply(text) == "yes"


@pytest.mark.parametrize("text", ["no", "nahi", "mat karo", "no thanks", "cancel", "nahi rehne do"])
def test_clear_no(text):
    assert read_reply(text) == "no"


@pytest.mark.parametrize(
    "text",
    ["yes but add a coke", "haan, two kar do", "ok", "sure?", "hmm", "maybe", "do",
     "no, make it two", "yes if it is under 300", "what is the total", "", "order"],
)
def test_everything_else_is_unclear(text):
    assert read_reply(text) == "unclear"


def test_cancel_question_accepts_cancel_as_yes():
    assert read_reply("cancel", "cancel") == "yes"
    assert read_reply("cancel it", "cancel") == "yes"
    assert read_reply("no", "cancel") == "no"


def test_language_follows_the_user():
    assert is_hinglish("Mujhe 300 ke andar spicy veg food chahiye")
    assert not is_hinglish("I want spicy veg food under 300", previous=True)
    assert is_hinglish("yes", previous=True)