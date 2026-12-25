from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_orders_user_key", "orders", type_="unique")
    op.create_index(
        "uq_orders_user_key",
        "orders",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_orders_user_key", table_name="orders")
    op.create_unique_constraint(
        "uq_orders_user_key", "orders", ["user_id", "idempotency_key"]
    )