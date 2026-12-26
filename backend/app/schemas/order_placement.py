import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.order_preview import PreviewLine


class PlaceOrderRequest(BaseModel):
    """Prices, totals, fees and user IDs are never accepted from a client."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: uuid.UUID
    # Send the same key again to retry safely. NUL bytes cannot be stored.
    idempotency_key: str | None = Field(
        default=None, strict=True, min_length=1, max_length=200, pattern=r"^[^\x00]*$"
    )
    # Only true or false; "yes" and 1 are refused.
    acknowledge_high_value: bool = Field(default=False, strict=True)


class OrderView(BaseModel):
    order_id: uuid.UUID
    status: str
    restaurant_id: str
    items: list[PreviewLine]
    subtotal: int
    delivery_fee: int
    total: int
    eta_minutes: int
    delivery_address: str
    placed_at: datetime