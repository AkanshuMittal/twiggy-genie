import pytest
from pydantic import ValidationError

from app.core.cities import CITY_REFERENCE_POINTS
from app.core.config import Settings
from app.services.delivery_pricing import UnserviceableError, delivery_fee
from app.services.eta import distance_to_city_km, travel_minutes

BANDS = Settings(_env_file=None).delivery_fee_bands


@pytest.mark.parametrize(
    ("distance", "fee"),
    [(0, 20), (2, 20), (2.01, 30), (5, 30), (5.01, 40), (8, 40), (8.01, 50), (12, 50)],
)
def test_fee_boundaries(distance, fee):
    assert delivery_fee(distance, BANDS) == fee


@pytest.mark.parametrize("distance", [12.01, 12.5, 100])
def test_above_12_km_is_unserviceable(distance):
    with pytest.raises(UnserviceableError):
        delivery_fee(distance, BANDS)


def test_bands_are_configurable():
    assert delivery_fee(3, ((3, 7),)) == 7


@pytest.mark.parametrize("bands", [(), ((5, 30), (2, 20)), ((2, 20), (2, 30))])
def test_invalid_bands_are_rejected(bands):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, delivery_fee_bands=bands)


def test_eta_uses_the_same_distance():
    lat, lng = CITY_REFERENCE_POINTS["Delhi"]
    distance = distance_to_city_km("Delhi", lat + 0.03, lng)
    assert travel_minutes("Delhi", lat + 0.03, lng, 60) == -(-distance // 1)