import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_QUANTITY = 100  # same limit as the cart_items database constraint

DishId = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]
Quantity = Annotated[int, Field(strict=True, ge=1, le=MAX_QUANTITY)]


class AddCartItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: DishId
    quantity: Quantity  # sets the amount; it does not add to it


class UpdateCartItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Quantity


class CartLine(BaseModel):
    item_id: uuid.UUID
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int
    allowed: bool  # false if the dish stopped being orderable after it was added
    blocked_reason: str | None


class CartView(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    subtotal: int
    allergen_notice: str | None