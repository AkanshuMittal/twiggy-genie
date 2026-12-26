import math
from collections.abc import Iterable

from app.core.cities import CITY_REFERENCE_POINTS, canonical_city

_EARTH_RADIUS_KM = 6371.0


def distance_km(start: tuple[float, float], end: tuple[float, float]) -> float:
    """Straight-line (haversine) distance between two (lat, lng) points."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*start, *end))
    half = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(half))


def distance_to_city_km(city: str, lat: float, lng: float) -> float:
    """The one delivery distance used for both ETA and the delivery fee."""
    return distance_km((lat, lng), CITY_REFERENCE_POINTS[canonical_city(city)])


def travel_minutes(city: str, lat: float, lng: float, speed_kmph: float) -> int:
    """Whole minutes, rounded up, from a restaurant to the city's reference point."""
    if speed_kmph <= 0:
        raise ValueError("Travel speed must be positive")
    return math.ceil(distance_to_city_km(city, lat, lng) / speed_kmph * 60)


def eta_minutes(prep_minutes: Iterable[int], travel: int) -> int:
    """Longest preparation time plus travel. Needs at least one dish."""
    return max(prep_minutes) + travel