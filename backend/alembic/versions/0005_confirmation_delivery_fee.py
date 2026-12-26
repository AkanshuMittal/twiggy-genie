from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = "ck_order_confirmations_delivery_fee_not_negative"


def upgrade() -> None:
    # Existing rows get 0, so their old totals no longer match a new quote.
    op.add_column(
        "order_confirmations",
        sa.Column("delivery_fee", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_check_constraint(op.f(_CHECK), "order_confirmations", "delivery_fee >= 0")


def downgrade() -> None:
    op.drop_constraint(op.f(_CHECK), "order_confirmations", type_="check")
    op.drop_column("order_confirmations", "delivery_fee")