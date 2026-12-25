"""Allergen vocabulary and normalisation.

Deterministic and free of framework code, so signup, profile updates and, later,
the eval endpoint and dataset seeding can share it.
"""

from collections.abc import Iterable

CANONICAL_ALLERGENS = (
    "dairy",
    "gluten",
    "soy",
    "peanut",
    "tree_nut",
    "egg",
    "shellfish",
    "fish",
)

# Add a synonym only when it can mean exactly one canonical value.
ALLERGEN_SYNONYMS = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "soya": "soy",
    "prawn": "shellfish",
    "prawns": "shellfish",
}


class UnsupportedAllergenError(ValueError):
    def __init__(self, values: list[str]) -> None:
        self.values = values
        rejected = ", ".join(repr(value) for value in values)
        supported = ", ".join(CANONICAL_ALLERGENS)
        super().__init__(
            f"Unsupported allergen(s): {rejected}. Supported values: {supported}."
        )


def normalize_allergens(values: Iterable[str]) -> list[str]:
    """Return canonical values without duplicates, in the order first given.

    If any value is unsupported, the whole input is rejected. Nothing is dropped.
    """
    normalized: list[str] = []
    unsupported: list[str] = []
    for value in values:
        cleaned = value.strip().lower()
        canonical = ALLERGEN_SYNONYMS.get(cleaned, cleaned)
        if canonical in CANONICAL_ALLERGENS:
            normalized.append(canonical)
        else:
            unsupported.append(value)

    if unsupported:
        raise UnsupportedAllergenError(unsupported)
    return list(dict.fromkeys(normalized))