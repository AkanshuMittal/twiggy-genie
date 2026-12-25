from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status

from app.api.deps import CurrentUser, DbSession
from app.core.cities import UnsupportedCityError
from app.schemas.commerce import Menu, RestaurantResult, SearchQuery
from app.services import restaurant_service

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])

RestaurantId = Annotated[str, Path(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("", response_model=list[RestaurantResult])
def search_restaurants(
    filters: Annotated[SearchQuery, Query()],
    current_user: CurrentUser,
    db: DbSession,
) -> list[RestaurantResult]:
    try:
        return restaurant_service.search_restaurants(db, current_user.profile, filters)
    except UnsupportedCityError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "UNSUPPORTED_CITY", "message": str(error)},
        ) from None


@router.get("/{restaurant_id}/menu", response_model=Menu)
def get_menu(
    restaurant_id: RestaurantId, current_user: CurrentUser, db: DbSession
) -> Menu:
    try:
        return restaurant_service.get_menu(db, current_user.profile, restaurant_id)
    except restaurant_service.RestaurantNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found"
        ) from None