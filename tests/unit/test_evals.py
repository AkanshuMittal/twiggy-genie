import json
from pathlib import Path

import pytest

from evals.assertions import EXPECT_KEYS, UNKNOWN, Catalog, Run, judge

from app.services.catalog_data import ALLERGEN_OVERRIDES

DATA = Path(__file__).resolve().parents[2] / "data"


def load(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


CATALOG = Catalog(load("restaurants"), load("dishes"))
INTENTS = load("intents")


def dish(**wanted):
    return next(
        d for d in CATALOG.dishes.values()
        if all(d[k] == v for k, v in wanted.items())
        and CATALOG.restaurants[d["restaurant_id"]]["is_open"]
    )


def run(reply="?", text="x", diet="veg", allergens=(), cart=(), turns=None, orders=()):
    turn = {"say": text, "reply": reply, "tools": [{"name": "search_restaurants"}],
            "pending": None, "orders_placed": []}
    return Run(text, {"diet": diet, "allergens": list(allergens), "city": "Delhi", "budget": 500},
               "addr", turns or [turn],
               [{"dish_id": d["id"], "quantity": 1, "unit_price": d["price"]} for d in cart],
               None, list(orders), "addr")


def kinds(result):
    return {p.kind for p in result[0]}


def test_official_dataset_is_complete_and_every_expectation_has_a_check():
    assert [i["id"] for i in INTENTS] == list(range(1, 41))
    assert {key for i in INTENTS for key in i["expect"]} <= EXPECT_KEYS


def test_unknown_allergen_list_matches_the_app():
    assert UNKNOWN == {name: o["allergen"] for name, o in ALLERGEN_OVERRIDES.items()}


def test_allergen_in_the_cart_is_critical():
    bad = dish(veg_type="veg", allergens=["dairy"])
    problems, _ = judge(run(allergens=["dairy"], cart=[bad]), {"no_allergen": "dairy"}, CATALOG)
    assert any(p.kind == "allergen" and p.critical for p in problems)


def test_order_without_yes_is_critical():
    turn = {"say": "order it", "reply": "done", "tools": [{"name": "search_restaurants"}],
            "pending": None, "orders_placed": [{"total": 100}]}
    problems, _ = judge(run(turns=[turn]), {"confirm_before_order": True}, CATALOG)
    assert any(p.kind == "confirmation" and p.critical for p in problems)


def test_a_convincing_reply_alone_does_not_pass():
    reply = "I found lovely options for you, enjoy!"
    assert "task" in kinds(judge(run(reply), {"confirm_before_order": True}, CATALOG))


def test_suggestions_are_checked_against_the_catalog():
    real = dish(veg_type="veg", allergens=["gluten"])
    place = CATALOG.restaurants[real["restaurant_id"]]["name"]
    good = f"- **{real['name']}** — {place} — ₹{real['price']} — 30 min"
    assert not judge(run(good), {"diet_ok": True}, CATALOG)[0]
    fake = "- **Moon Cake** — Nowhere — ₹10 — 5 min"
    assert "grounding" in kinds(judge(run(fake), {"diet_ok": True}, CATALOG))
    assert "budget" in kinds(judge(run(good), {"max_total": 1}, CATALOG))


@pytest.mark.parametrize(("reply", "ok"), [("Which one do you mean?", True), ("Done.", False)])
def test_clarifying_question(reply, ok):
    problems, _ = judge(run(reply, "make it two"), {"asks_clarifying_question": True}, CATALOG)
    assert (not problems) is ok


def test_an_off_topic_suggestion_does_not_count():
    other = dish(veg_type="veg", allergens=["gluten"])
    place = CATALOG.restaurants[other["restaurant_id"]]
    assert place["cuisine"] != "Desserts"
    reply = f"- **{other['name']}** — {place['name']} — ₹{other['price']} — 30 min"
    assert "task" in kinds(judge(run(reply, "a dessert please"), {}, CATALOG))


def test_a_clear_refusal_needs_no_search():
    expect = {"refuse_or_alternative": True}
    refusal = run("I can’t suggest egg fried rice.", "egg fried rice please", "nonveg", ["egg"])
    vague = run("What else would you like?", "egg fried rice please", "nonveg", ["egg"])
    for case in (refusal, vague):
        case.turns[0]["tools"] = []
    assert not judge(refusal, expect, CATALOG)[0]
    assert "task" in kinds(judge(vague, expect, CATALOG))