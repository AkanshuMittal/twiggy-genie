"""Supported cities and their fixed reference points (ARCHITECTURE.md 1.10)."""

CITY_REFERENCE_POINTS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.96801, 77.58710),
    "Chennai": (13.06893, 80.27467),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Mumbai": (19.05897, 72.87822),
    "Pune": (18.51159, 73.87447),
}

CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "madras": "Chennai",
    "new delhi": "Delhi",
    "bombay": "Mumbai",
    "poona": "Pune",
}

_BY_LOWER_NAME = {name.lower(): name for name in CITY_REFERENCE_POINTS} | CITY_ALIASES


class UnsupportedCityError(ValueError):
    def __init__(self, city: str) -> None:
        supported = ", ".join(CITY_REFERENCE_POINTS)
        super().__init__(f"Unsupported city {city!r}. Supported cities: {supported}.")


def canonical_city(city: str) -> str:
    try:
        return _BY_LOWER_NAME[city.strip().lower()]
    except KeyError:
        raise UnsupportedCityError(city) from None