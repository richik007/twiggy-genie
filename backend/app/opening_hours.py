"""Is a restaurant open? Times are Indian Standard Time; overnight hours like 18:00-02:00 work too."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from app import clock
from app.settings import app_settings


def get_current_time_in_india() -> datetime:
    """The shared clock (which tests can control), converted to Indian time for comparing with opening hours."""
    return clock.get_current_time_in_utc().astimezone(ZoneInfo(app_settings.timezone_used_for_opening_hours))


def convert_hh_mm_text_into_clock_time(hh_mm_text: str) -> time:
    hour_text, minute_text = hh_mm_text.split(":")
    return time(int(hour_text), int(minute_text))


def check_if_restaurant_is_open_at_this_moment(restaurant, moment_to_check: datetime) -> bool:
    if not restaurant.is_open:
        return False
    if not app_settings.refuse_orders_outside_opening_hours:
        return True
    if not restaurant.opens_at or not restaurant.closes_at:
        return True
    opening_time = convert_hh_mm_text_into_clock_time(restaurant.opens_at)
    closing_time = convert_hh_mm_text_into_clock_time(restaurant.closes_at)
    clock_time_to_check = moment_to_check.time()
    if opening_time == closing_time:
        return True
    if opening_time < closing_time:
        return opening_time <= clock_time_to_check < closing_time
    return clock_time_to_check >= opening_time or clock_time_to_check < closing_time
