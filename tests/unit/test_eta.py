import pytest

from app.core.cities import (
    CITY_REFERENCE_POINTS,
    UnsupportedCityError,
    canonical_city,
)
from app.services.eta import eta_minutes, travel_minutes


@pytest.mark.parametrize(
    ("given", "expected"),
    [("Delhi", "Delhi"), (" new delhi ", "Delhi"), ("BANGALORE", "Bengaluru")],
)
def test_city_names_and_aliases(given, expected):
    assert canonical_city(given) == expected


def test_unsupported_city():
    with pytest.raises(UnsupportedCityError):
        canonical_city("Jaipur")


@pytest.mark.parametrize("city", list(CITY_REFERENCE_POINTS))
def test_no_travel_at_the_reference_point(city):
    assert travel_minutes(city, *CITY_REFERENCE_POINTS[city], 20) == 0


def test_travel_time_at_20_kmph():
    lat, lng = CITY_REFERENCE_POINTS["Delhi"]
    # 0.089 degrees of latitude is about 9.9 km: 29.7 minutes, rounded up.
    assert travel_minutes("Delhi", lat + 0.089, lng, 20) == 30


def test_eta_is_longest_preparation_plus_travel():
    assert eta_minutes([10, 25, 15], 12) == 37


def test_speed_must_be_positive():
    with pytest.raises(ValueError):
        travel_minutes("Delhi", 28.6, 77.2, 0)