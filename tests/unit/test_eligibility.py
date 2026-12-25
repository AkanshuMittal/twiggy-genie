from types import SimpleNamespace

import pytest

from app.core.allergens import CANONICAL_ALLERGENS
from app.services.eligibility import allergen_status, block_reasons

NOT_FISH = [a for a in CANONICAL_ALLERGENS if a != "fish"]


def _dish(**changes):
    values = dict(
        veg_type="veg", jain_friendly=True, allergens=["dairy"], unknown_allergens=[]
    )
    return SimpleNamespace(**values | changes)


def _codes(dish, diet="nonveg", allergens=()):
    return [reason.code for reason in block_reasons(dish, diet, list(allergens))]


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain", "allowed"),
    [
        ("veg", "veg", False, True), ("veg", "egg", False, False),
        ("jain", "veg", True, True), ("jain", "veg", False, False),
        ("eggetarian", "egg", False, True), ("eggetarian", "nonveg", False, False),
        ("nonveg", "nonveg", False, True), ("unknown", "veg", True, False),
    ],
)
def test_diet(diet, veg_type, jain, allowed):
    dish = _dish(veg_type=veg_type, jain_friendly=jain)
    assert (_codes(dish, diet) == []) is allowed


@pytest.mark.parametrize("allergen", NOT_FISH)
def test_listed_allergen_blocks(allergen):
    dish = _dish(allergens=[allergen])
    assert _codes(dish, allergens=[allergen]) == ["ALLERGEN_LISTED"]


@pytest.mark.parametrize("allergens", [[], None])
def test_missing_information_blocks_allergy_users(allergens):
    dish = _dish(allergens=allergens)
    assert allergen_status(dish) == "missing"
    assert _codes(dish, allergens=["peanut"]) == ["ALLERGEN_MISSING"]


def test_unknown_allergen_blocks_only_that_allergy():
    dish = _dish(allergens=["peanut"], unknown_allergens=["gluten"])
    assert _codes(dish, allergens=["gluten"]) == ["ALLERGEN_UNKNOWN"]
    assert _codes(dish, allergens=["egg"]) == []


def test_declared_list_without_the_allergen_is_allowed_as_declared_only():
    dish = _dish(allergens=["dairy"])
    assert _codes(dish, allergens=["peanut"]) == []
    assert allergen_status(dish) == "declared"


@pytest.mark.parametrize("veg_type", ["veg", "egg"])
def test_fish_allergy_allows_declared_veg_and_egg_dishes(veg_type):
    assert _codes(_dish(veg_type=veg_type), allergens=["fish"]) == []


def test_fish_allergy_blocks_nonveg_dishes():
    dish = _dish(veg_type="nonveg")
    assert _codes(dish, allergens=["fish"]) == ["ALLERGEN_UNKNOWN"]


def test_fish_allergy_still_needs_a_filled_list():
    assert _codes(_dish(allergens=[]), allergens=["fish"]) == ["ALLERGEN_MISSING"]


@pytest.mark.parametrize(
    "changes", [{"allergens": ["fish"]}, {"unknown_allergens": ["fish"]}]
)
def test_listed_or_unknown_fish_blocks_even_a_veg_dish(changes):
    assert _codes(_dish(**changes), allergens=["fish"]) != []


def test_user_without_allergies_is_not_blocked():
    for dish in (
        _dish(allergens=[]),
        _dish(allergens=None),
        _dish(unknown_allergens=["fish"]),
    ):
        assert _codes(dish) == []


def test_synonym_is_understood():
    dish = _dish(allergens=["peanut"])
    assert _codes(dish, allergens=[" GroundNut "]) == ["ALLERGEN_LISTED"]


def test_unsupported_profile_value_blocks():
    assert _codes(_dish(), allergens=["sesame"]) == ["PROFILE_ALLERGEN_UNSUPPORTED"]