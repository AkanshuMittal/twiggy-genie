from pathlib import Path

import pytest

from app.services.catalog_data import CatalogError, load_catalog, prepare_catalog

DATA = Path(__file__).resolve().parents[2] / "data"

RESTAURANT = {
    "id": "R1", "name": "A", "city": "Delhi", "cuisine": "Seafood",
    "description": "d", "lat": 28.6, "lng": 77.2, "rating": 4.0,
    "open_hours": "10:00-23:00", "is_open": True, "price_band": 2,
}
DISH = {
    "id": "D1", "restaurant_id": "R1", "name": "Idli", "veg_type": "veg",
    "jain_friendly": True, "spice_level": 1, "allergens": [],
    "price": 100, "prep_minutes": 10, "rating": 4.1,
}


def test_empty_and_null_allergens_stay_as_they_are():
    dishes = [DISH, DISH | {"id": "D2", "allergens": None}]
    _, prepared = prepare_catalog([RESTAURANT], dishes)
    assert [d["allergens"] for d in prepared] == [[], None]
    assert all("empty_list_reviewed" not in d for d in prepared)


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Fish Fry (Large)", ["fish"]), ("Bhel Puri", ["gluten"]), ("Idli", [])],
)
def test_unknown_allergen_overrides(name, expected):
    _, prepared = prepare_catalog([RESTAURANT], [DISH | {"name": name}])
    assert prepared[0]["unknown_allergens"] == expected


@pytest.mark.parametrize(
    "change",
    [
        {"allergens": ["sesame"]},
        {"restaurant_id": "R9"},
        {"price": "100"},
        {"invented_field": True},
    ],
)
def test_bad_dish_stops_the_load(change):
    with pytest.raises(CatalogError):
        prepare_catalog([RESTAURANT], [DISH | change])


def test_duplicate_ids_are_rejected():
    with pytest.raises(CatalogError):
        prepare_catalog([RESTAURANT], [DISH, DISH])


@pytest.mark.skipif(not (DATA / "dishes.json").exists(), reason="dataset not in data/")
def test_real_dataset():
    restaurants, dishes = load_catalog(DATA)
    assert (len(restaurants), len(dishes)) == (120, 3000)
    assert sum(d["unknown_allergens"] == ["gluten"] for d in dishes) == 64
    assert sum(d["unknown_allergens"] == ["fish"] for d in dishes) == 93