"""Search restaurants and read menus."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import DatabaseSession, LoggedInUser
from app.schemas import RestaurantMenuResponse, RestaurantSearchFilters, RestaurantSearchResponse
from app.services.restaurant_search import (
    get_restaurant_menu_marking_which_dishes_are_safe,
    search_restaurants_showing_only_dishes_safe_for_this_user,
)

router_for_restaurants_and_menus = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router_for_restaurants_and_menus.get("", response_model=RestaurantSearchResponse)
def search_restaurants_for_logged_in_user(
    search_filters: Annotated[RestaurantSearchFilters, Query()],
    logged_in_user: LoggedInUser,
    database_session: DatabaseSession,
) -> RestaurantSearchResponse:
    return search_restaurants_showing_only_dishes_safe_for_this_user(database_session, logged_in_user, search_filters)


@router_for_restaurants_and_menus.get("/{restaurant_id}/menu", response_model=RestaurantMenuResponse)
def show_restaurant_menu_with_safety_marks(
    restaurant_id: str,
    logged_in_user: LoggedInUser,
    database_session: DatabaseSession,
    only_safe: bool = False,
    avoid_allergens: Annotated[list[str] | None, Query()] = None,
) -> RestaurantMenuResponse:
    return get_restaurant_menu_marking_which_dishes_are_safe(
        database_session, logged_in_user, restaurant_id, only_safe, avoid_allergens
    )
