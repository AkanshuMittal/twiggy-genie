from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.cities import canonical_city
from app.core.config import get_settings
from app.models.catalog import Dish, Restaurant
from app.models.user import UserProfile
from app.schemas.commerce import Menu, MenuDish, RestaurantResult, SearchFilters
from app.services.eligibility import (
    ALLERGEN_NOTICE,
    allergen_status,
    block_reasons,
)
from app.services.eta import eta_minutes, travel_minutes


class RestaurantNotFoundError(LookupError):
    pass


class RestaurantClosedError(Exception):
    pass


def ensure_open(restaurant: Restaurant) -> None:
    """Cart and order services must call this before accepting an order."""
    if not restaurant.is_open:
        raise RestaurantClosedError(f"{restaurant.name} is closed and takes no orders.")


def _matches(dish: Dish, profile: UserProfile, filters: SearchFilters, travel: int) -> bool:
    """All dish-level conditions must hold for the same dish."""
    if filters.veg and dish.veg_type != "veg":
        return False
    if filters.max_price is not None and dish.price > filters.max_price:
        return False
    if (
        filters.max_eta_minutes is not None
        and dish.prep_minutes + travel > filters.max_eta_minutes
    ):
        return False
    return not block_reasons(dish, profile.diet, profile.allergens)


def search_restaurants(
    db: Session, profile: UserProfile, filters: SearchFilters
) -> list[RestaurantResult]:
    """Open restaurants in the user's city that have at least one matching dish.

    The ETA uses the longest preparation time among the matching dishes.
    """
    city = canonical_city(profile.city)
    query = select(Restaurant).where(
        Restaurant.city == city, Restaurant.is_open.is_(True)
    )
    if filters.cuisine is not None:
        query = query.where(func.lower(Restaurant.cuisine) == filters.cuisine.lower())
    if filters.min_rating is not None:
        query = query.where(Restaurant.rating >= Decimal(str(filters.min_rating)))
    restaurants = db.scalars(query).all()
    if not restaurants:
        return []

    dishes = defaultdict(list)
    ids = [restaurant.id for restaurant in restaurants]
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id.in_(ids))):
        dishes[dish.restaurant_id].append(dish)

    speed = get_settings().travel_speed_kmph
    results = []
    for restaurant in restaurants:
        travel = travel_minutes(city, restaurant.lat, restaurant.lng, speed)
        matching = [
            dish
            for dish in dishes[restaurant.id]
            if _matches(dish, profile, filters, travel)
        ]
        if matching:
            results.append(
                RestaurantResult(
                    restaurant_id=restaurant.id,
                    name=restaurant.name,
                    cuisine=restaurant.cuisine,
                    rating=float(restaurant.rating),
                    eta_minutes=eta_minutes((d.prep_minutes for d in matching), travel),
                    is_open=restaurant.is_open,
                    allergen_notice=ALLERGEN_NOTICE if profile.allergens else None,
                )
            )
    return sorted(results, key=lambda r: (r.eta_minutes, -r.rating, r.restaurant_id))


def get_menu(db: Session, profile: UserProfile, restaurant_id: str) -> Menu:
    """Every dish of the restaurant, each marked allowed or blocked for this user."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise RestaurantNotFoundError("Restaurant not found")

    query = (
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.name, Dish.id)
    )
    items = []
    for dish in db.scalars(query):
        messages = [r.message for r in block_reasons(dish, profile.diet, profile.allergens)]
        if not restaurant.is_open:
            messages.insert(0, "The restaurant is closed.")
        items.append(
            MenuDish(
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish.allergens,
                unknown_allergens=dish.unknown_allergens,
                allergen_status=allergen_status(dish),
                prep_minutes=dish.prep_minutes,
                allowed=not messages,
                blocked_reason=" ".join(messages) or None,
            )
        )
    return Menu(
        restaurant_id=restaurant.id,
        name=restaurant.name,
        cuisine=restaurant.cuisine,
        rating=float(restaurant.rating),
        is_open=restaurant.is_open,
        dishes=items,
        allergen_notice=ALLERGEN_NOTICE,
    )