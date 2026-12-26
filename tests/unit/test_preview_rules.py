from datetime import datetime, timedelta, timezone

import pytest

from app.schemas.order_preview import PreviewLine
from app.services.preview_service import (
    needs_extra_approval,
    snapshot_hash,
    time_status,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("total", "needed"), [(1, False), (2000, False), (2001, True), (5000, True)]
)
def test_extra_approval_threshold(total, needed):
    assert needs_extra_approval(total) is needed


def _line(dish_id="D1", price=100, quantity=1) -> PreviewLine:
    return PreviewLine(
        dish_id=dish_id, name=dish_id, unit_price=price,
        quantity=quantity, line_total=price * quantity,
    )


def test_snapshot_hash():
    a, b = _line("D1"), _line("D2")
    original = snapshot_hash("R1", "Road", [a, b], 3.0, 30)
    assert snapshot_hash("R1", "Road", [b, a], 3.0, 30) == original
    for changed in (
        snapshot_hash("R2", "Road", [a, b], 3.0, 30),
        snapshot_hash("R1", "Lane", [a, b], 3.0, 30),
        snapshot_hash("R1", "Road", [a], 3.0, 30),
        snapshot_hash("R1", "Road", [_line("D1", price=101), b], 3.0, 30),
        snapshot_hash("R1", "Road", [_line("D1", quantity=2), b], 3.0, 30),
        snapshot_hash("R1", "Road", [a, b], 3.5, 30),
        snapshot_hash("R1", "Road", [a, b], 3.0, 40),
    ):
        assert changed != original


@pytest.mark.parametrize(
    ("used_at", "seconds_left", "status"),
    [(None, 1, "ACTIVE"), (None, 0, "EXPIRED"), (None, -1, "EXPIRED"),
     (NOW, 1, "USED"), (NOW, -1, "USED")],
)
def test_time_status(used_at, seconds_left, status):
    assert time_status(used_at, NOW + timedelta(seconds=seconds_left), NOW) == status