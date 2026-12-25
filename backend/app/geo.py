"""Distance and delivery-time maths. Delivery ETA = preparation time + rider travel time."""

import math

from app.settings import app_settings

EARTH_RADIUS_IN_KM = 6371.0
GUESSED_DISTANCE_IN_KM_WHEN_A_LOCATION_IS_UNKNOWN = 4.0


def calculate_straight_line_distance_in_km_between_two_map_points(
    first_latitude: float, first_longitude: float, second_latitude: float, second_longitude: float
) -> float:
    """The haversine formula: distance 'as the crow flies' on a round Earth."""
    first_latitude_radians = math.radians(first_latitude)
    second_latitude_radians = math.radians(second_latitude)
    latitude_difference_radians = second_latitude_radians - first_latitude_radians
    longitude_difference_radians = math.radians(second_longitude - first_longitude)
    half_chord_length_squared = (
        math.sin(latitude_difference_radians / 2) ** 2
        + math.cos(first_latitude_radians) * math.cos(second_latitude_radians) * math.sin(longitude_difference_radians / 2) ** 2
    )
    return 2 * EARTH_RADIUS_IN_KM * math.asin(math.sqrt(half_chord_length_squared))


def find_distance_in_km_from_user_to_restaurant(user_map_point: tuple[float, float] | None, restaurant) -> float:
    if user_map_point is None or restaurant.lat is None or restaurant.lng is None:
        return GUESSED_DISTANCE_IN_KM_WHEN_A_LOCATION_IS_UNKNOWN
    user_latitude, user_longitude = user_map_point
    exact_distance = calculate_straight_line_distance_in_km_between_two_map_points(
        user_latitude, user_longitude, restaurant.lat, restaurant.lng
    )
    return round(exact_distance, 2)


def calculate_rider_travel_minutes_for_this_distance(distance_in_km: float) -> int:
    riding_minutes = math.ceil(distance_in_km / app_settings.rider_speed_in_km_per_hour * 60)
    return app_settings.minutes_for_rider_pickup_and_handover + riding_minutes


def calculate_delivery_eta_as_prep_time_plus_travel_time(preparation_minutes: int, distance_in_km: float) -> int:
    return int(preparation_minutes) + calculate_rider_travel_minutes_for_this_distance(distance_in_km)
