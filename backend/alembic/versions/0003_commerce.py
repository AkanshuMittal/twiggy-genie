"""M2: catalogue, cart, confirmation and order tables.

Revision ID: 0003
Revises: 0002
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out here so that later code changes cannot alter this migration.
ALLERGENS = (
    "ARRAY['dairy', 'gluten', 'soy', 'peanut', 'tree_nut', 'egg', "
    "'shellfish', 'fish']::text[]"
)


def _column(name: str, type_: sa.types.TypeEngine, null: bool = False, **kw) -> sa.Column:
    return sa.Column(name, type_, nullable=null, **kw)


def _time(name: str, null: bool = False, default_now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=null,
        server_default=sa.func.now() if default_now else None,
    )


def _pk(table: str) -> sa.PrimaryKeyConstraint:
    return sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}"))


def _fk(name: str, columns: list[str], targets: list[str], **kw) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(columns, targets, name=name, **kw)


def _uq(name: str, *columns: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint(*columns, name=name)


def _ck(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    op.create_table(
        "restaurants",
        _column("id", sa.Text()),
        _column("name", sa.Text()),
        _column("city", sa.Text()),
        _column("cuisine", sa.Text()),
        _column("description", sa.Text()),
        _column("lat", sa.Double()),
        _column("lng", sa.Double()),
        _column("rating", sa.Numeric(2, 1)),
        _column("open_hours", sa.Text()),
        _column("is_open", sa.Boolean()),
        _column("price_band", sa.Integer()),
        _pk("restaurants"),
        _ck("restaurants", "rating_range", "rating BETWEEN 0 AND 5"),
        _ck("restaurants", "price_band_range", "price_band BETWEEN 1 AND 3"),
    )
    op.create_index("ix_restaurants_city_cuisine", "restaurants", ["city", "cuisine"])

    op.create_table(
        "dishes",
        _column("id", sa.Text()),
        _column("restaurant_id", sa.Text()),
        _column("name", sa.Text()),
        _column("veg_type", sa.Text()),
        _column("jain_friendly", sa.Boolean()),
        _column("spice_level", sa.Integer()),
        _column("allergens", postgresql.ARRAY(sa.Text()), null=True),
        _column("price", sa.Integer()),
        _column("prep_minutes", sa.Integer()),
        _column("rating", sa.Numeric(2, 1)),
        _column(
            "unknown_allergens",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
        ),
        _column("empty_list_reviewed", sa.Boolean(), server_default=sa.false()),
        _column("allergen_reviewed_by", sa.Text(), null=True),
        _time("allergen_reviewed_at", null=True),
        _column("allergen_review_source", sa.Text(), null=True),
        _pk("dishes"),
        _fk("fk_dishes_restaurant", ["restaurant_id"], ["restaurants.id"]),
        _uq("uq_dishes_id_restaurant", "id", "restaurant_id"),
        _ck("dishes", "veg_type_valid", "veg_type IN ('veg', 'egg', 'nonveg')"),
        _ck("dishes", "spice_range", "spice_level BETWEEN 0 AND 5"),
        _ck("dishes", "price_positive", "price > 0"),
        _ck("dishes", "prep_positive", "prep_minutes > 0"),
        _ck("dishes", "rating_range", "rating BETWEEN 0 AND 5"),
        _ck("dishes", "allergens_supported", f"allergens <@ {ALLERGENS}"),
        _ck("dishes", "unknown_supported", f"unknown_allergens <@ {ALLERGENS}"),
        _ck(
            "dishes",
            "review_has_provenance",
            "NOT empty_list_reviewed OR (allergen_reviewed_by IS NOT NULL "
            "AND allergen_reviewed_at IS NOT NULL "
            "AND allergen_review_source IS NOT NULL)",
        ),
    )
    op.create_index("ix_dishes_restaurant_id", "dishes", ["restaurant_id"])

    op.create_table(
        "carts",
        _column("id", sa.Uuid()),
        _column("user_id", sa.Uuid()),
        _column("restaurant_id", sa.Text(), null=True),
        _column("version", sa.Integer(), server_default=sa.text("0")),
        _time("updated_at", default_now=True),
        _pk("carts"),
        _fk("fk_carts_user", ["user_id"], ["users.id"]),
        _fk("fk_carts_restaurant", ["restaurant_id"], ["restaurants.id"]),
        _uq("uq_carts_user_id", "user_id"),
        _uq("uq_carts_id_user", "id", "user_id"),
        _uq("uq_carts_id_restaurant", "id", "restaurant_id"),
        _ck("carts", "version_not_negative", "version >= 0"),
    )

    op.create_table(
        "cart_items",
        _column("id", sa.Uuid()),
        _column("cart_id", sa.Uuid()),
        _column("restaurant_id", sa.Text()),
        _column("dish_id", sa.Text()),
        _column("quantity", sa.Integer()),
        _pk("cart_items"),
        _fk(
            "fk_cart_items_cart_restaurant",
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            ondelete="CASCADE",
        ),
        _fk(
            "fk_cart_items_dish_restaurant",
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
        ),
        _uq("uq_cart_items_cart_dish", "cart_id", "dish_id"),
        _ck("cart_items", "quantity_range", "quantity BETWEEN 1 AND 100"),
    )
    op.create_index("ix_cart_items_dish_id", "cart_items", ["dish_id"])

    op.create_table(
        "order_confirmations",
        _column("id", sa.Uuid()),
        _column("user_id", sa.Uuid()),
        _column("cart_id", sa.Uuid()),
        _column("restaurant_id", sa.Text()),
        _column("cart_version", sa.Integer()),
        _column("snapshot_hash", sa.Text()),
        _column("total", sa.Integer()),
        _column("budget_limit", sa.Integer()),
        _column("over_budget", sa.Boolean()),
        _column("requires_extra_approval", sa.Boolean()),
        _time("created_at", default_now=True),
        _time("expires_at"),
        _time("used_at", null=True),
        _pk("order_confirmations"),
        _fk("fk_order_confirmations_user", ["user_id"], ["users.id"]),
        _fk(
            "fk_order_confirmations_restaurant",
            ["restaurant_id"],
            ["restaurants.id"],
        ),
        _fk(
            "fk_order_confirmations_cart_user",
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
        ),
        _uq("uq_order_confirmations_id_user", "id", "user_id"),
        _uq(
            "uq_order_confirmations_id_user_restaurant",
            "id",
            "user_id",
            "restaurant_id",
        ),
        _ck("order_confirmations", "total_positive", "total > 0"),
        _ck("order_confirmations", "expires_after_created", "expires_at > created_at"),
    )
    for name, columns in (
        ("ix_order_confirmations_cart_user", ["cart_id", "user_id"]),
        ("ix_order_confirmations_user_id", ["user_id"]),
        ("ix_order_confirmations_restaurant_id", ["restaurant_id"]),
    ):
        op.create_index(name, "order_confirmations", columns)

    op.create_table(
        "orders",
        _column("id", sa.Uuid()),
        _column("user_id", sa.Uuid()),
        _column("restaurant_id", sa.Text()),
        _column("confirmation_id", sa.Uuid()),
        _column("idempotency_key", sa.Text(), null=True),
        _column("total", sa.Integer()),
        _column("delivery_address", sa.Text()),
        _column("eta_minutes", sa.Integer()),
        _time("placed_at", default_now=True),
        _time("cancelled_at", null=True),
        _pk("orders"),
        _fk("fk_orders_user", ["user_id"], ["users.id"]),
        _fk("fk_orders_restaurant", ["restaurant_id"], ["restaurants.id"]),
        _fk(
            "fk_orders_confirmation_user_restaurant",
            ["confirmation_id", "user_id", "restaurant_id"],
            [
                "order_confirmations.id",
                "order_confirmations.user_id",
                "order_confirmations.restaurant_id",
            ],
        ),
        _uq("uq_orders_id_restaurant", "id", "restaurant_id"),
        _uq("uq_orders_confirmation_id", "confirmation_id"),
        _uq("uq_orders_user_key", "user_id", "idempotency_key"),
        _ck("orders", "key_length", "length(idempotency_key) BETWEEN 1 AND 200"),
        _ck("orders", "total_positive", "total > 0"),
        _ck("orders", "eta_positive", "eta_minutes > 0"),
    )
    op.create_index("ix_orders_user_placed", "orders", ["user_id", "placed_at"])
    op.create_index("ix_orders_restaurant_id", "orders", ["restaurant_id"])

    op.create_table(
        "order_items",
        _column("id", sa.Uuid()),
        _column("order_id", sa.Uuid()),
        _column("restaurant_id", sa.Text()),
        _column("dish_id", sa.Text()),
        _column("dish_name", sa.Text()),
        _column("unit_price", sa.Integer()),
        _column("quantity", sa.Integer()),
        _pk("order_items"),
        _fk(
            "fk_order_items_order_restaurant",
            ["order_id", "restaurant_id"],
            ["orders.id", "orders.restaurant_id"],
            ondelete="CASCADE",
        ),
        _fk(
            "fk_order_items_dish_restaurant",
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
        ),
        _uq("uq_order_items_order_dish", "order_id", "dish_id"),
        _ck("order_items", "quantity_positive", "quantity > 0"),
        _ck("order_items", "unit_price_positive", "unit_price > 0"),
    )
    op.create_index("ix_order_items_dish_id", "order_items", ["dish_id"])


def downgrade() -> None:
    # Dropping a table also drops its indexes. Children go first.
    for table in (
        "order_items",
        "orders",
        "order_confirmations",
        "cart_items",
        "carts",
        "dishes",
        "restaurants",
    ):
        op.drop_table(table)