import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

MaxTotal = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]

class PreviewRequest(BaseModel):
    """Optional. Prices, totals and user IDs are never accepted from a client."""

    model_config = ConfigDict(extra="forbid")

   # A budget stated for this order (BR-11). It replaces the profile default.
    max_total: MaxTotal | None = None


class PreviewLine(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int


class ConfirmationView(BaseModel):
    """A stored confirmation. It is a quote, not an approval and not an order.

    items, subtotal, eta_minutes and delivery_address are filled only while the
    confirmation is ACTIVE, because only then do they match what was previewed.
    """

    confirmation_id: uuid.UUID
    status: Literal["ACTIVE", "EXPIRED", "USED", "OUTDATED"]
    status_reason: str | None
    restaurant_id: str
    delivery_fee: int
    total: int
    budget_limit: int
    over_budget: bool
    requires_extra_approval: bool
    expires_at: datetime
    items: list[PreviewLine] | None
    subtotal: int | None
    eta_minutes: int | None
    delivery_address: str | None
    allergen_notice: str | None
    message: str