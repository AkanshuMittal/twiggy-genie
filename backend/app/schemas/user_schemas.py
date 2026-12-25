import uuid
from datetime import datetime
from enum import Enum
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from app.core.allergens import normalize_allergens

from app.models.user import User


class Diet(str, Enum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
City = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Allergen = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=50),
]


class ProfileData(BaseModel):
    """A complete profile. Used by signup, PUT /me and, later, the eval endpoint.

    Every field is required, so an update can never silently clear allergens.
    """

    model_config = ConfigDict(extra="forbid")

    full_name: FullName
    address: Address
    city: City
    diet: Diet
    allergens: list[Allergen] = Field(max_length=20)
    default_budget: int = Field(strict=True, ge=0, le=1_000_000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergen_values(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)


class UserResponse(BaseModel):
    """Public view of a user. It has no password fields by design."""

    id: uuid.UUID
    email: str
    full_name: str
    address: str
    city: str
    diet: Diet
    allergens: list[str]
    default_budget: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_user(cls, user: User) -> "UserResponse":
        profile = user.profile
        return cls(
            id=user.id,
            email=user.email,
            full_name=profile.full_name,
            address=profile.address,
            city=profile.city,
            diet=Diet(profile.diet),
            allergens=profile.allergens,
            default_budget=profile.default_budget,
            created_at=user.created_at,
            updated_at=profile.updated_at,
        )