"""Needs migration 0003. All data is rolled back by the session_factory fixture."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import Dish, Restaurant
from app.services.catalog_data import load_catalog, prepare_catalog
from app.services.catalog_seed import seed_catalog

DATA = Path(__file__).resolve().parents[2] / "data"


def _catalog() -> tuple[list[dict], list[dict]]:
    tag = uuid.uuid4().hex
    restaurant = {
        "id": f"SR-{tag}", "name": "A", "city": "Delhi", "cuisine": "Test",
        "description": "d", "lat": 28.6, "lng": 77.2, "rating": 4.0,
        "open_hours": "10:00-23:00", "is_open": True, "price_band": 2,
    }
    dish = {
        "id": f"SD-{tag}", "restaurant_id": restaurant["id"], "name": "Idli",
        "veg_type": "veg", "jain_friendly": True, "spice_level": 1,
        "allergens": [], "price": 100, "prep_minutes": 10, "rating": 4.1,
    }
    return prepare_catalog([restaurant], [dish])


def _count(db, model, records) -> int:
    ids = [record["id"] for record in records]
    return db.scalar(select(func.count()).select_from(model).where(model.id.in_(ids)))


def test_repeated_seeding_updates_without_duplicates(session_factory):
    restaurants, dishes = _catalog()
    with session_factory() as db:
        seed_catalog(db, restaurants, dishes)
        seed_catalog(db, restaurants, [dishes[0] | {"price": 150}])
    with session_factory() as db:
        assert _count(db, Restaurant, restaurants) == 1
        assert _count(db, Dish, dishes) == 1
        dish = db.get(Dish, dishes[0]["id"])
        assert dish.price == 150
        assert dish.empty_list_reviewed is False


@pytest.mark.parametrize(
    ("change", "kept"),
    [({"price": 150}, True), ({"allergens": ["dairy"]}, False), ({"name": "X"}, False)],
)
def test_review_is_kept_only_while_data_is_unchanged(session_factory, change, kept):
    restaurants, dishes = _catalog()
    with session_factory() as db:
        seed_catalog(db, restaurants, dishes)
        dish = db.get(Dish, dishes[0]["id"])
        dish.empty_list_reviewed = True
        dish.allergen_reviewed_by = "test reviewer"
        dish.allergen_reviewed_at = datetime.now(timezone.utc)
        dish.allergen_review_source = "test fixture"
        db.commit()
        seed_catalog(db, restaurants, [dishes[0] | change])
    with session_factory() as db:
        dish = db.get(Dish, dishes[0]["id"])
        assert dish.empty_list_reviewed is kept
        assert (dish.allergen_reviewed_by is not None) is kept


@pytest.mark.skipif(not (DATA / "dishes.json").exists(), reason="dataset not in data/")
def test_full_dataset_seeds_twice(session_factory):
    restaurants, dishes = load_catalog(DATA)
    for _ in range(2):
        with session_factory() as db:
            seed_catalog(db, restaurants, dishes)
        with session_factory() as db:
            assert _count(db, Restaurant, restaurants) == 120
            assert _count(db, Dish, dishes) == 3000