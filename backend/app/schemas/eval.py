from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.allergens import normalize_allergens
from app.schemas.user_schemas import Allergen, City, Diet


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet
    allergens: list[Allergen] = Field(max_length=20)
    city: City
    budget: int = Field(strict=True, ge=0, le=1_000_000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergen_values(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)  # unknown values are refused, not dropped


class EvalTokenResponse(BaseModel):
    """Only the token: no user ID, email or profile."""

    token: str