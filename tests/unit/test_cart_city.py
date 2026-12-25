import pytest

from app.core.cities import UnsupportedCityError
from app.services.cart_service import CartError, _restaurant, check_city
from app.services.restaurant_service import RestaurantNotFoundError


@pytest.mark.parametrize(
    ("profile_city", "restaurant_city"),
    [("Delhi", "Delhi"), (" new delhi ", "Delhi"), ("BOMBAY", "Mumbai")],
)
def test_matching_city(profile_city, restaurant_city):
    check_city(profile_city, restaurant_city)


def test_different_city():
    with pytest.raises(CartError) as error:
        check_city("Delhi", "Mumbai")
    assert error.value.code == "CITY_MISMATCH"


def test_unsupported_city():
    with pytest.raises(UnsupportedCityError):
        check_city("Jaipur", "Delhi")


class _NoRows:
    def get(self, model, key):
        return None


def test_missing_restaurant_is_reported():
    with pytest.raises(RestaurantNotFoundError):
        _restaurant(_NoRows(), "R-missing")  # type: ignore[arg-type]