"""City names, and 'where is this user on the map?'."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import RestaurantTable, UserAccountTable

OLD_OR_OTHER_CITY_NAMES_MAPPED_TO_STANDARD_NAMES = {
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "new delhi": "delhi",
    "calcutta": "kolkata",
    "madras": "chennai",
    "gurgaon": "gurugram",
    "poona": "pune",
}


def convert_city_name_to_standard_spelling(city_name: str | None) -> str:
    tidy_city_name = " ".join(str(city_name or "").strip().lower().split())
    return OLD_OR_OTHER_CITY_NAMES_MAPPED_TO_STANDARD_NAMES.get(tidy_city_name, tidy_city_name)


def find_city_centre_as_average_position_of_its_restaurants(
    database_session: Session, city_name: str
) -> tuple[float, float] | None:
    """Used when a user has a city but no address pin (all eval-token users are like that)."""
    average_latitude, average_longitude = database_session.execute(
        select(func.avg(RestaurantTable.lat), func.avg(RestaurantTable.lng)).where(
            RestaurantTable.city == city_name,
            RestaurantTable.lat.is_not(None),
            RestaurantTable.lng.is_not(None),
        )
    ).one()
    if average_latitude is None or average_longitude is None:
        return None
    return float(average_latitude), float(average_longitude)


def find_users_map_point_for_distance_calculations(
    database_session: Session, user: UserAccountTable, city_being_searched: str | None = None
) -> tuple[float, float] | None:
    city_being_searched = convert_city_name_to_standard_spelling(city_being_searched) or user.city
    user_has_a_pin_in_this_city = user.lat is not None and user.lng is not None and city_being_searched == user.city
    if user_has_a_pin_in_this_city:
        return user.lat, user.lng
    if not city_being_searched:
        return None
    return find_city_centre_as_average_position_of_its_restaurants(database_session, city_being_searched)
