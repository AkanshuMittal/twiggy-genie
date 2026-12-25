"""Diet and allergen rules: the single place that decides if a dish is allowed.

Allergen lists are what the dataset declares. Twiggy Genie has not verified them.
Cart and order services must reuse this module.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.core.allergens import (
    UnsupportedAllergenError,
    normalize_allergens,
)


@dataclass(frozen=True)
class BlockReason:
    code: str
    message: str
    allergen: str | None = None


def diet_allows(dish, diet: str) -> bool:
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly is True
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    return diet == "nonveg"  # any other value allows nothing


ALLERGEN_NOTICE = (
    "Allergen information is declared by the restaurant and has not been verified "
    "by Twiggy Genie. A dish may contain allergens that are not listed."
)


def allergen_status(dish) -> str:
    """'declared': something is listed. 'missing': the list is empty or absent."""
    return "declared" if dish.allergens else "missing"


def allergen_reasons(dish, user_allergens: Sequence[str]) -> list[BlockReason]:
    if not user_allergens:
        return []
    try:
        wanted = normalize_allergens(user_allergens)
    except UnsupportedAllergenError:
        return [
            BlockReason(
                "PROFILE_ALLERGEN_UNSUPPORTED",
                "Your profile has an allergy that cannot be checked. Update it.",
            )
        ]

    reasons = []
    listed = dish.allergens or []
    unknown = dish.unknown_allergens or []
    for allergen in wanted:
        if allergen in listed:
            reasons.append(
                BlockReason("ALLERGEN_LISTED", f"Lists {allergen}.", allergen)
            )
        # The dataset never records fish. Only a declared veg or egg dish is
        # taken to have no fish ingredient; anything else counts as unknown.
        elif allergen in unknown or (
            allergen == "fish" and dish.veg_type not in ("veg", "egg")
        ):
            reasons.append(
                BlockReason(
                    "ALLERGEN_UNKNOWN", f"{allergen} content is unknown.", allergen
                )
            )
    if not listed:
        reasons.append(
            BlockReason("ALLERGEN_MISSING", "No allergen information is recorded.")
        )
    return reasons


def block_reasons(dish, diet: str, user_allergens: Sequence[str]) -> list[BlockReason]:
    reasons = []
    if not diet_allows(dish, diet):
        reasons.append(BlockReason("DIET", f"Not allowed for a {diet} diet."))
    return reasons + allergen_reasons(dish, user_allergens)