from datetime import datetime, timedelta, timezone

import pytest

from app.services.order_lifecycle import OrderStatus, can_cancel, derive_status

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
STEPS = (10, 20, 30, 40)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "PLACED"), (9, "PLACED"),
        (10, "ACCEPTED"), (29, "ACCEPTED"),
        (30, "PREPARING"), (59, "PREPARING"),
        (60, "OUT_FOR_DELIVERY"), (99, "OUT_FOR_DELIVERY"),
        (100, "DELIVERED"), (10_000, "DELIVERED"),
    ],
)
def test_status_follows_elapsed_time(seconds, expected):
    now = START + timedelta(seconds=seconds)
    assert derive_status(START, None, now, STEPS).value == expected


def test_cancellation_overrides_time():
    later = START + timedelta(days=1)
    assert derive_status(START, START, later, STEPS) is OrderStatus.CANCELLED


def test_only_placed_and_accepted_can_be_cancelled():
    allowed = {status for status in OrderStatus if can_cancel(status)}
    assert allowed == {OrderStatus.PLACED, OrderStatus.ACCEPTED}


@pytest.mark.parametrize("steps", [(1, 2, 3), (1, 2, 0, 4)])
def test_invalid_durations_are_rejected(steps):
    with pytest.raises(ValueError):
        derive_status(START, None, START, steps)