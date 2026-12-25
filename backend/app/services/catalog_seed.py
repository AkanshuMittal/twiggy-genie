from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.catalog import Dish, Restaurant

_BATCH = 500


def _upsert(db: Session, model, rows: list[dict]) -> None:
    """Writes dataset columns (and unknown_allergens) only.
    """
    table = model.__table__
    for start in range(0, len(rows), _BATCH):
        statement = insert(table).values(rows[start : start + _BATCH])
        new = statement.excluded
        changes = {name: new[name] for name in rows[0] if name != "id"}
        db.execute(statement.on_conflict_do_update(index_elements=["id"], set_=changes))


def seed_catalog(db: Session, restaurants: list[dict], dishes: list[dict]) -> None:
    """Takes the output of prepare_catalog. Nothing is ever deleted."""
    try:
        _upsert(db, Restaurant, restaurants)
        _upsert(db, Dish, dishes)
        db.commit()
    except Exception:
        db.rollback()
        raise