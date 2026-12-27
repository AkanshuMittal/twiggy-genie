import json

from genie import views
from genie.mcp_client import ToolOutcome


def restaurant(number: int, name: str) -> dict:
    return {
        "restaurant_id": f"R{number:03}",
        "name": name,
        "cuisine": "Chinese",
        "rating": 4.0,
        "eta_minutes": 30 + number,
    }


FOUND = ToolOutcome(
    True,
    [restaurant(n, f"Place {n}") for n in range(1, 10)] + [restaurant(10, "Royal Point 3")],
    "",
    "",
)


def names(asked: str) -> list[str]:
    shown = json.loads(views.for_model("search_restaurants", FOUND, asked))
    assert shown["total_found"] == 10
    return [r["name"] for r in shown["restaurants"]]


def test_a_named_restaurant_is_shown_even_when_it_is_far_down_the_list():
    assert names("add 2 Veg Manchurian from royal point 3")[0] == "Royal Point 3"


def test_without_a_name_the_first_six_are_shown_in_order():
    assert names("something spicy") == [f"Place {n}" for n in range(1, 7)]