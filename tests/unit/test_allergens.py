import pytest

from app.core.allergens import (
    ALLERGEN_SYNONYMS,
    CANONICAL_ALLERGENS,
    UnsupportedAllergenError,
    normalize_allergens,
)


def test_vocabulary_is_exactly_the_approved_eight():
    assert set(CANONICAL_ALLERGENS) == {
        "dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish", "fish",
    }


@pytest.mark.parametrize("allergen", CANONICAL_ALLERGENS)
def test_canonical_value_is_kept(allergen):
    assert normalize_allergens([allergen]) == [allergen]


@pytest.mark.parametrize(
    ("given", "expected"),
    [("DAIRY", "dairy"), ("  Fish  ", "fish"), ("\tTree_Nut\n", "tree_nut")],
)
def test_case_and_outer_whitespace_are_normalised(given, expected):
    assert normalize_allergens([given]) == [expected]


@pytest.mark.parametrize(
    ("synonym", "canonical"),
    [
        ("peanuts", "peanut"),
        ("groundnut", "peanut"),
        ("soya", "soy"),
        ("prawn", "shellfish"),
        ("prawns", "shellfish"),
    ],
)
def test_synonym_is_mapped(synonym, canonical):
    assert normalize_allergens([f" {synonym.upper()} "]) == [canonical]


def test_no_untested_synonyms_were_added():
    assert set(ALLERGEN_SYNONYMS) == {"peanuts", "groundnut", "soya", "prawn", "prawns"}


def test_duplicates_are_removed_without_losing_distinct_allergies():
    given = ["Peanuts", "fish", "groundnut", "peanut", "prawn", "shellfish", "FISH"]
    assert normalize_allergens(given) == ["peanut", "fish", "shellfish"]


def test_empty_list_is_allowed():
    assert normalize_allergens([]) == []


@pytest.mark.parametrize(
    "value",
    ["chicken", "moongfali", "nuts", "tree nut", "milk", "sea food", "", "   "],
)
def test_unsupported_value_is_rejected(value):
    with pytest.raises(UnsupportedAllergenError) as error:
        normalize_allergens([value])
    assert error.value.values == [value]


def test_one_invalid_value_rejects_the_whole_list():
    with pytest.raises(UnsupportedAllergenError) as error:
        normalize_allergens(["peanut", "chicken", "fish", "moongfali"])
    assert error.value.values == ["chicken", "moongfali"]