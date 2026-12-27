from genie import grounding

MENU = {
    "name": "Dosa Co 25",
    "dishes": [
        {"name": "Chole Bhature (Special)", "price": 272, "allowed": True},
        {"name": "Chole Bhature (Regular)", "price": 272, "allowed": True},
        {"name": "Kadai Paneer", "price": 272, "allowed": False},
    ],
}


def run(reply: str, seen=None) -> str:
    checked = grounding.ReplyFilter(grounding.from_menu(MENU) if seen is None else seen, False)
    for letter in reply:  # as small as a stream can get
        checked.feed(letter)
    checked.finish()
    return checked.text


def test_a_real_line_and_plain_text_pass_unchanged():
    reply = "Here you go:\n- **Chole Bhature (Regular)** — Dosa Co 25 — ₹272 — 37 min\nPick one."
    assert run(reply) == reply


def test_a_missing_size_label_is_put_back_without_listing_a_dish_twice():
    reply = (
        "- **Chole Bhature** — Dosa Co 25 — ₹272 — 37 min\n"
        "- **Chole Bhature (Regular)** — Dosa Co 25 — ₹272 — 37 min"
    )
    out = run(reply)
    assert "**Chole Bhature (Special)**" in out
    assert out.count("(Regular)") == 1


def test_invented_dishes_are_removed_and_the_user_is_told():
    reply = "Try these:\n- **Chicken Biryani** — Delhi Delight — ₹280 — 30 min\n"
    out = run(reply, seen=[])
    assert "Delhi Delight" not in out
    assert "could not verify" in out


def test_a_wrong_price_or_a_blocked_dish_is_removed():
    assert "₹99" not in run("- **Chole Bhature (Regular)** — Dosa Co 25 — ₹99 — 3 min")
    assert "Kadai" not in run("- **Kadai Paneer** — Dosa Co 25 — ₹272 — 3 min")


def test_asking_for_a_dish_made_of_your_allergen_is_refused():
    assert "egg fried rice" in grounding.refusal("egg fried rice please", ["egg"], False)
    assert "prawn curry" in grounding.refusal("I want prawn curry", ["shellfish"], False)
    assert grounding.refusal("egg fried rice please", ["peanut"], False) == ""
    assert grounding.refusal("chinese food, I am allergic to soy", ["soy"], False) == ""
    assert grounding.refusal("fried rice, no egg curry", ["egg"], False) == ""


def test_an_empty_search_is_admitted_once():
    assert "no restaurant" in grounding.nothing_found("What dessert?", "Mumbai", False)
    assert grounding.nothing_found("Sorry, there are none.", "Mumbai", False) == ""