import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.catalog import Dish, Restaurant
from app.models.user import User


class Cart(Base):
    """One per user. It is emptied after an order, not deleted."""

    __tablename__ = "carts"
    __table_args__ = (
        ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_carts_user"),
        ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name="fk_carts_restaurant"
        ),
        UniqueConstraint("user_id", name="uq_carts_user_id"),
        UniqueConstraint("id", "user_id", name="uq_carts_id_user"),
        UniqueConstraint("id", "restaurant_id", name="uq_carts_id_restaurant"),
        CheckConstraint("version >= 0", name="version_not_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID]
    restaurant_id: Mapped[str | None] = mapped_column(Text)  # null when empty
    version: Mapped[int] = mapped_column(server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship()
    restaurant: Mapped[Restaurant | None] = relationship()
    items: Mapped[list["CartItem"]] = relationship(
        back_populates="cart",
        primaryjoin="Cart.id == CartItem.cart_id",
        foreign_keys="CartItem.cart_id",
        cascade="all, delete-orphan",
    )


class CartItem(Base):
    """Set restaurant_id explicitly; the database checks it against cart and dish."""

    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            name="fk_cart_items_cart_restaurant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_items_dish_restaurant",
        ),
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
        CheckConstraint("quantity BETWEEN 1 AND 100", name="quantity_range"),
        Index("ix_cart_items_dish_id", "dish_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    cart_id: Mapped[uuid.UUID]
    restaurant_id: Mapped[str] = mapped_column(Text)
    dish_id: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int]

    cart: Mapped[Cart] = relationship(
        back_populates="items",
        primaryjoin="CartItem.cart_id == Cart.id",
        foreign_keys="CartItem.cart_id"
    )
    dish: Mapped[Dish] = relationship(
        primaryjoin="CartItem.dish_id == Dish.id", foreign_keys="CartItem.dish_id"
    )