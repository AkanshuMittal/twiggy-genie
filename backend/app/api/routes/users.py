from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.user_schemas import ProfileData, UserResponse
from app.services.user_service import update_profile

router = APIRouter(prefix="/api/users", tags=["users"])


# There is deliberately no user ID in these URLs or bodies: identity comes
# only from the token.
@router.get("/me", response_model=UserResponse)
def read_me(current_user: CurrentUser) -> UserResponse:
    return UserResponse.from_user(current_user)


@router.put("/me", response_model=UserResponse)
def update_me(
    payload: ProfileData, current_user: CurrentUser, db: DbSession
) -> UserResponse:
    return UserResponse.from_user(update_profile(db, current_user, payload))