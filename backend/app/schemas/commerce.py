from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Cuisine = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=50,
        pattern=r"^[^\x00]*$",  # PostgreSQL rejects NUL characters
    ),
]

RestaurantId = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]
MaxPrice = Annotated[int, Field(ge=1, le=100_000)]
MinRating = Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]
MaxEtaMinutes = Annotated[int, Field(ge=1, le=1440)]

class SearchFilters(BaseModel):
    """City, diet and allergies are not filters: they come from the user's profile."""

    model_config = ConfigDict(extra="forbid", strict=True)

    cuisine: Cuisine | None = None
    veg: bool | None = None
    max_price: int | None = Field(default=None, ge=1, le=100_000)
    min_rating: float | None = Field(default=None, ge=0, le=5, allow_inf_nan=False)
    max_eta_minutes: int | None = Field(default=None, ge=1, le=1440)


class SearchQuery(SearchFilters):
    """SearchFilters read from a URL, where every value arrives as text."""

    model_config = ConfigDict(extra="forbid", strict=False)
    
class RestaurantResult(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    eta_minutes: int
    is_open: bool
    allergen_notice: str | None


class MenuDish(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    unknown_allergens: list[str]
    allergen_status: str
    prep_minutes: int
    allowed: bool
    blocked_reason: str | None


class Menu(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    is_open: bool
    dishes: list[MenuDish]
    allergen_notice: str