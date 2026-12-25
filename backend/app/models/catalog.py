from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Double,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.allergens import CANONICAL_ALLERGENS
from app.db.base import Base

_ALLERGEN_ARRAY = (
    "ARRAY[" + ", ".join(f"'{name}'" for name in CANONICAL_ALLERGENS) + "]::text[]"
)


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating_range"),
        CheckConstraint("price_band BETWEEN 1 AND 3", name="price_band_range"),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
    )

    # Dataset fields only. The ID is the dataset ID, for example R001.
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    cuisine: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)  # untrusted: never expose it
    lat: Mapped[float] = mapped_column(Double)
    lng: Mapped[float] = mapped_column(Double)
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1))
    open_hours: Mapped[str] = mapped_column(Text)
    is_open: Mapped[bool]
    price_band: Mapped[int]

    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant")


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name="fk_dishes_restaurant"
        ),
        # Target of the composite foreign keys on cart and order lines.
        UniqueConstraint("id", "restaurant_id", name="uq_dishes_id_restaurant"),
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="veg_type_valid"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_range"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("prep_minutes > 0", name="prep_positive"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating_range"),
        CheckConstraint(f"allergens <@ {_ALLERGEN_ARRAY}", name="allergens_supported"),
        CheckConstraint(
            f"unknown_allergens <@ {_ALLERGEN_ARRAY}", name="unknown_supported"
        ),
        CheckConstraint(
            "NOT empty_list_reviewed OR (allergen_reviewed_by IS NOT NULL "
            "AND allergen_reviewed_at IS NOT NULL "
            "AND allergen_review_source IS NOT NULL)",
            name="review_has_provenance",
        ),
        Index("ix_dishes_restaurant_id", "restaurant_id"),
    )

    # Dataset fields
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    veg_type: Mapped[str] = mapped_column(Text)
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str] | None] = mapped_column(ARRAY(Text))  # null: unknown
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1))

    # Added fields, not in the dataset
    unknown_allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    empty_list_reviewed: Mapped[bool] = mapped_column(server_default=false())
    allergen_reviewed_by: Mapped[str | None] = mapped_column(Text)
    allergen_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    allergen_review_source: Mapped[str | None] = mapped_column(Text)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")