"""Insert or update the catalogue by dataset ID, in one transaction."""

from sqlalchemy import and_, case, false, null
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.catalog import Dish, Restaurant

_BATCH = 500
_REVIEW_DEFAULTS = {
    "empty_list_reviewed": false(),
    "allergen_reviewed_by": null(),
    "allergen_reviewed_at": null(),
    "allergen_review_source": null(),
}


def _upsert(db: Session, model, rows: list[dict]) -> None:
    table = model.__table__
    for start in range(0, len(rows), _BATCH):
        statement = insert(table).values(rows[start : start + _BATCH])
        new = statement.excluded
        changes = {name: new[name] for name in rows[0] if name != "id"}

        if model is Dish:
            # Keep a manual review only while the reviewed data is unchanged.
            unchanged = and_(
                table.c["name"] == new["name"],
                table.c["allergens"].is_not_distinct_from(new["allergens"]),
            )
            for column, cleared in _REVIEW_DEFAULTS.items():
                changes[column] = case((unchanged, table.c[column]), else_=cleared)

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