"""Needs migration 0004."""

from sqlalchemy import text


def test_idempotency_key_index_is_partial(session_factory):
    with session_factory() as db:
        definition = db.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_orders_user_key'")
        )
    assert "UNIQUE" in definition
    assert "WHERE (idempotency_key IS NOT NULL)" in definition