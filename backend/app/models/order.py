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
from app.models.cart import Cart
from app.models.catalog import Dish, Restaurant
from app.models.user import User


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_order_confirmations_user"
        ),
        ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name="fk_order_confirmations_restaurant",
        ),
        ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name="fk_order_confirmations_cart_user",
        ),
        UniqueConstraint("id", "user_id", name="uq_order_confirmations_id_user"),
        UniqueConstraint(
            "id",
            "user_id",
            "restaurant_id",
            name="uq_order_confirmations_id_user_restaurant",
        ),
        CheckConstraint("total > 0", name="total_positive"),
        CheckConstraint("delivery_fee >= 0", name="delivery_fee_not_negative"),
        CheckConstraint("expires_at > created_at", name="expires_after_created"),
        Index("ix_order_confirmations_cart_user", "cart_id", "user_id"),
        Index("ix_order_confirmations_user_id", "user_id"),
        Index("ix_order_confirmations_restaurant_id", "restaurant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID]
    cart_id: Mapped[uuid.UUID]
    restaurant_id: Mapped[str] = mapped_column(Text)
    cart_version: Mapped[int]
    snapshot_hash: Mapped[str] = mapped_column(Text)
    delivery_fee: Mapped[int] = mapped_column(server_default=text("0"))
    total: Mapped[int]  # items plus delivery fee: the amount payable
    budget_limit: Mapped[int]
    over_budget: Mapped[bool]
    requires_extra_approval: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    cart: Mapped[Cart] = relationship(
        primaryjoin="OrderConfirmation.cart_id == Cart.id", foreign_keys="OrderConfirmation.cart_id"
    )
    restaurant: Mapped[Restaurant] = relationship()


class Order(Base):
    """Has no status column: status is derived from placed_at and cancelled_at."""

    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_orders_user"),
        ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name="fk_orders_restaurant"
        ),
        ForeignKeyConstraint(
            ["confirmation_id", "user_id", "restaurant_id"],
            [
                "order_confirmations.id",
                "order_confirmations.user_id",
                "order_confirmations.restaurant_id",
            ],
            name="fk_orders_confirmation_user_restaurant",
        ),
        UniqueConstraint("id", "restaurant_id", name="uq_orders_id_restaurant"),
        UniqueConstraint("confirmation_id", name="uq_orders_confirmation_id"),
        # A key is unique per user. Orders without a key are not indexed.
        Index(
            "uq_orders_user_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        CheckConstraint("length(idempotency_key) BETWEEN 1 AND 200", name="key_length"),
        CheckConstraint("total > 0", name="total_positive"),
        CheckConstraint("eta_minutes > 0", name="eta_positive"),
        Index("ix_orders_user_placed", "user_id", "placed_at"),
        Index("ix_orders_restaurant_id", "restaurant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID]
    restaurant_id: Mapped[str] = mapped_column(Text)
    confirmation_id: Mapped[uuid.UUID]
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    total: Mapped[int]
    delivery_address: Mapped[str] = mapped_column(Text)
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship()
    restaurant: Mapped[Restaurant] = relationship()
    confirmation: Mapped[OrderConfirmation] = relationship(
        primaryjoin="Order.confirmation_id == OrderConfirmation.id",
        foreign_keys="Order.confirmation_id",
    )
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        primaryjoin="Order.id == OrderItem.order_id",
        foreign_keys="OrderItem.order_id",
        cascade="all, delete-orphan",
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "restaurant_id"],
            ["orders.id", "orders.restaurant_id"],
            name="fk_order_items_order_restaurant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_order_items_dish_restaurant",
        ),
        UniqueConstraint("order_id", "dish_id", name="uq_order_items_order_dish"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price > 0", name="unit_price_positive"),
        Index("ix_order_items_dish_id", "dish_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID]
    restaurant_id: Mapped[str] = mapped_column(Text)
    dish_id: Mapped[str] = mapped_column(Text)
    dish_name: Mapped[str] = mapped_column(Text)  # snapshot at order time
    unit_price: Mapped[int]  # snapshot at order time
    quantity: Mapped[int]

    order: Mapped[Order] = relationship(
        back_populates="items",
        primaryjoin="OrderItem.order_id == Order.id",
        foreign_keys="OrderItem.order_id",
    )
    dish: Mapped[Dish] = relationship(
        primaryjoin="OrderItem.dish_id == Dish.id", foreign_keys="OrderItem.dish_id"
    )