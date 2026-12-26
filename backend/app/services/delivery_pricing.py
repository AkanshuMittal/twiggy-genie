from collections.abc import Sequence


class UnserviceableError(Exception):
    def __init__(self, distance_km: float, limit_km: float) -> None:
        super().__init__(
            f"This restaurant is {distance_km:.3f} km away. "
            f"Delivery is available only up to {limit_km:g} km."
        )


def delivery_fee(distance_km: float, bands: Sequence[tuple[float, int]]) -> int:
    """The fee of the first band that reaches the distance. Limits are inclusive."""
    for limit_km, fee in bands:
        if distance_km <= limit_km:
            return fee
    raise UnserviceableError(distance_km, bands[-1][0])