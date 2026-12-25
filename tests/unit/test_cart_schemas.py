import pytest
from pydantic import ValidationError

from app.schemas.cart import AddCartItem, UpdateCartItem


@pytest.mark.parametrize("quantity", [1, 100])
def test_valid_quantity(quantity):
    assert AddCartItem(dish_id="D0001", quantity=quantity).quantity == quantity


@pytest.mark.parametrize("quantity", [0, -1, 101, 1.5, "2", True, None])
def test_invalid_quantity(quantity):
    with pytest.raises(ValidationError):
        AddCartItem(dish_id="D0001", quantity=quantity)
    with pytest.raises(ValidationError):
        UpdateCartItem(quantity=quantity)


@pytest.mark.parametrize("extra", [{"price": 1}, {"user_id": "x"}])
def test_client_cannot_send_price_or_user(extra):
    with pytest.raises(ValidationError):
        AddCartItem(dish_id="D0001", quantity=1, **extra)


@pytest.mark.parametrize("dish_id", ["", "bad id", "a\x00b", "x" * 65])
def test_invalid_dish_id(dish_id):
    with pytest.raises(ValidationError):
        AddCartItem(dish_id=dish_id, quantity=1)