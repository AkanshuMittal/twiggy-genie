"""Test users for the automated evaluator."""

import secrets
import uuid

from fastapi import APIRouter, HTTPException

from app.api.deps import DbSession
from app.core.cities import UnsupportedCityError, canonical_city
from app.core.security import create_access_token
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.schemas.user_schemas import ProfileData
from app.services.user_service import create_user

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
def create_eval_token(payload: EvalTokenRequest, db: DbSession) -> EvalTokenResponse:
    """Create a fresh user for this profile and return a normal login token."""
    try:
        city = canonical_city(payload.city)  # before anything is written
    except UnsupportedCityError as error:
        detail = {"code": "UNSUPPORTED_CITY", "message": str(error)}
        raise HTTPException(status_code=422, detail=detail) from None

    # The evaluator sends no name or address, but the profile requires both.
    profile = ProfileData(
        full_name="Evaluator Test User",
        address=f"Evaluator placeholder address, {city}",
        city=city,
        diet=payload.diet,
        allergens=payload.allergens,
        default_budget=payload.budget,
    )
    # Nobody logs in with this account: the password is random and never stored.
    user = create_user(
        db,
        f"eval-{uuid.uuid4().hex}@eval.invalid",
        secrets.token_urlsafe(32),
        profile,
    )
    return EvalTokenResponse(token=create_access_token(user.id))