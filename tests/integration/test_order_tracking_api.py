import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models import Order, User
from app.schemas.order_placement import PlaceOrderRequest
from app.services import order_service
from tests.integration.test_order_placement_api import (  # noqa: F401 (fixtures)
    _code,
    _place,
    committed,
    ready,
)
from tests.integration.test_order_preview_api import account, shop  # noqa: F401

ORDERS = "/api/orders"
# Seconds since placement, in the middle of each status for the steps below.
AGES = {
    "PLACED": 30,
    "ACCEPTED": 90,
    "PREPARING": 250,
    "OUT_FOR_DELIVERY": 700,
    "DELIVERED": 2000,
}


@pytest.fixture(autouse=True)
def fixed_steps(monkeypatch):
    """Do not depend on the developer's .env timings."""
    monkeypatch.setenv("ORDER_STEP_SECONDS", "[60, 60, 300, 600]")
    get_settings.cache_clear()


@pytest.fixture
def placed(client, ready):  # noqa: F811
    headers, _, confirmation_id = ready
    response = _place(client, headers, confirmation_id)
    assert response.status_code == 201, response.text
    return headers, response.json()


def _age(session_factory, order_id, seconds):
    """Pretend the order was placed `seconds` ago, by the database clock."""
    with session_factory() as db:
        now = db.scalar(select(func.clock_timestamp()))
        db.get(Order, uuid.UUID(order_id)).placed_at = now - timedelta(seconds=seconds)
        db.commit()


def _cancelled_at(session_factory, order_id):
    with session_factory() as db:
        return db.get(Order, uuid.UUID(order_id)).cancelled_at


def test_authentication_is_required(client):
    url = f"{ORDERS}/{uuid.uuid4()}"
    assert client.get(url).status_code == 401
    assert client.post(f"{url}/cancel").status_code == 401


def test_track_your_own_order(client, placed):
    headers, order = placed
    response = client.get(f"{ORDERS}/{order['order_id']}", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == order


def test_missing_and_foreign_orders_look_the_same(
    client, placed, account, session_factory  # noqa: F811
):
    headers, order = placed
    intruder, _ = account()
    cases = ((intruder, order["order_id"]), (headers, str(uuid.uuid4())))
    for who, order_id in cases:
        for response in (
            client.get(f"{ORDERS}/{order_id}", headers=who),
            client.post(f"{ORDERS}/{order_id}/cancel", headers=who),
        ):
            assert response.status_code == 404
            assert response.json()["detail"] == {
                "code": "ORDER_NOT_FOUND",
                "message": "Order not found",
                "rule": None,
            }
    assert _cancelled_at(session_factory, order["order_id"]) is None


def test_malformed_order_id(client, placed):
    headers, _ = placed
    assert client.get(f"{ORDERS}/abc", headers=headers).status_code == 422
    assert client.post(f"{ORDERS}/abc/cancel", headers=headers).status_code == 422


@pytest.mark.parametrize("status", AGES)
def test_every_lifecycle_status(client, placed, session_factory, status):
    headers, order = placed
    _age(session_factory, order["order_id"], AGES[status])
    response = client.get(f"{ORDERS}/{order['order_id']}", headers=headers)
    assert response.json()["status"] == status


@pytest.mark.parametrize("status", ["PLACED", "ACCEPTED"])
def test_cancel(client, placed, session_factory, status):
    headers, order = placed
    url = f"{ORDERS}/{order['order_id']}"
    _age(session_factory, order["order_id"], AGES[status])

    response = client.post(f"{url}/cancel", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CANCELLED"
    assert response.json()["total"] == order["total"]
    assert _cancelled_at(session_factory, order["order_id"]) is not None

    # it stays cancelled however much time passes
    _age(session_factory, order["order_id"], 5000)
    assert client.get(url, headers=headers).json()["status"] == "CANCELLED"


@pytest.mark.parametrize("status", ["PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"])
def test_too_late_to_cancel(client, placed, session_factory, status):
    headers, order = placed
    _age(session_factory, order["order_id"], AGES[status])
    response = client.post(f"{ORDERS}/{order['order_id']}/cancel", headers=headers)
    assert response.status_code == 409
    assert _code(response) == "CANCELLATION_NOT_ALLOWED"
    assert status in response.json()["detail"]["message"]
    assert _cancelled_at(session_factory, order["order_id"]) is None


def test_cancelling_twice(client, placed, session_factory):
    headers, order = placed
    url = f"{ORDERS}/{order['order_id']}/cancel"
    assert client.post(url, headers=headers).status_code == 200
    first = _cancelled_at(session_factory, order["order_id"])

    response = client.post(url, headers=headers)
    assert response.status_code == 409
    assert _code(response) == "ORDER_ALREADY_CANCELLED"
    assert _cancelled_at(session_factory, order["order_id"]) == first


def test_concurrent_cancellations(committed):  # noqa: F811
    """Real parallel connections; the fixture removes the rows afterwards."""
    user_id, confirmation_id = committed
    sessions = get_session_factory()
    with sessions() as db:
        user = db.get(User, user_id)
        request = PlaceOrderRequest(confirmation_id=confirmation_id)
        order_id = order_service.place_order(db, user, request)[0].order_id

    def attempt(_):
        with sessions() as db:
            user = db.get(User, user_id)
            try:
                return order_service.cancel_order(db, user, order_id).status
            except order_service.OrderError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = sorted(pool.map(attempt, range(4)))

    assert results == ["CANCELLED"] + ["ORDER_ALREADY_CANCELLED"] * 3