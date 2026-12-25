"""Load and check the dataset files. No database code."""

import json
import re
from pathlib import Path

from app.core.allergens import UnsupportedAllergenError, normalize_allergens

RESTAURANT_FIELDS = {
    "id": str, "name": str, "city": str, "cuisine": str, "description": str,
    "lat": float, "lng": float, "rating": float, "open_hours": str,
    "is_open": bool, "price_band": int,
}
DISH_FIELDS = {
    "id": str, "restaurant_id": str, "name": str, "veg_type": str,
    "jain_friendly": bool, "spice_level": int, "allergens": list,
    "price": int, "prep_minutes": int, "rating": float,
}

# Allergens recorded as unknown (ARCHITECTURE.md section 1.7). This is not
# verification: it only makes a dish more restricted.
ALLERGEN_OVERRIDES = {
    "Bhel Puri": {
        "allergen": "gluten",
        "reason": "Recipes often include wheat; the dataset tags peanut only",
        "author": "Twiggy Genie team",
        "date": "2026-12-25",
    },
    "Fish Fry": {
        "allergen": "fish",
        "reason": "Fish dish; the dataset never records fish",
        "author": "Twiggy Genie team",
        "date": "2026-12-25",
    },
}
_VARIANT = re.compile(r" \((Combo|Large|Regular|Special)\)$")


class CatalogError(ValueError):
    pass


def _check_record(record: dict, fields: dict[str, type]) -> None:
    label = record.get("id", "<no id>")
    if set(record) != set(fields):
        raise CatalogError(f"{label}: fields differ from the expected dataset schema")
    for name, expected in fields.items():
        value = record[name]
        if name == "allergens" and value is None:
            continue  # stays null, which means unknown
        accepted = (int, float) if expected is float else (expected,)
        if type(value) not in accepted:
            raise CatalogError(f"{label}: {name} has the wrong type")


def _check_unique_ids(records: list[dict]) -> None:
    if len({record["id"] for record in records}) != len(records):
        raise CatalogError("Duplicate ID in dataset")


def prepare_catalog(
    restaurants: list[dict], dishes: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Validate everything first, so a bad record stops the whole seed."""
    for record in restaurants:
        _check_record(record, RESTAURANT_FIELDS)
    _check_unique_ids(restaurants)
    restaurant_ids = {record["id"] for record in restaurants}

    prepared = []
    for record in dishes:
        _check_record(record, DISH_FIELDS)
        if record["restaurant_id"] not in restaurant_ids:
            raise CatalogError(f"{record['id']}: unknown restaurant")

        allergens = record["allergens"]
        if allergens is not None:
            if any(type(value) is not str for value in allergens):
                raise CatalogError(f"{record['id']}: allergens must be text")
            try:
                allergens = normalize_allergens(allergens)
            except UnsupportedAllergenError as error:
                raise CatalogError(f"{record['id']}: {error}") from None

        override = ALLERGEN_OVERRIDES.get(_VARIANT.sub("", record["name"]))
        unknown = [override["allergen"]] if override else []
        prepared.append(record | {"allergens": allergens, "unknown_allergens": unknown})
    _check_unique_ids(prepared)
    return restaurants, prepared


def load_catalog(data_dir: Path) -> tuple[list[dict], list[dict]]:
    def read(name: str) -> list[dict]:
        return json.loads((data_dir / name).read_text(encoding="utf-8"))

    return prepare_catalog(read("restaurants.json"), read("dishes.json"))