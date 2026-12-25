"""Order status, derived from timestamps. No database or framework code."""

from collections.abc import Sequence
from datetime import datetime
from enum import Enum


class OrderStatus(str, Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


_TIMED = (
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
)


def derive_status(
    placed_at: datetime,
    cancelled_at: datetime | None,
    now: datetime,
    step_seconds: Sequence[int],
) -> OrderStatus:
    """step_seconds holds one duration for each status before DELIVERED.

    Pass the database clock as `now`.
    """
    if len(step_seconds) != len(_TIMED) or any(step <= 0 for step in step_seconds):
        raise ValueError("step_seconds needs four positive durations")
    if cancelled_at is not None:
        return OrderStatus.CANCELLED

    elapsed = (now - placed_at).total_seconds()
    boundary = 0
    for status, duration in zip(_TIMED, step_seconds):
        boundary += duration
        if elapsed < boundary:
            return status
    return OrderStatus.DELIVERED


def can_cancel(status: OrderStatus) -> bool:
    return status in (OrderStatus.PLACED, OrderStatus.ACCEPTED)