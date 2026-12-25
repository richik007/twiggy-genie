"""The one place the app asks "what time is it?".

Opening hours, order timestamps, confirmation expiry and the order simulator all read the time from here.
Tests replace get_current_time_in_utc with a fake clock they can move forward, so "wait 40 minutes and check
the order is delivered" runs instantly and gives the same answer every time.
"""

from datetime import UTC, datetime


def get_current_time_in_utc() -> datetime:
    return datetime.now(UTC)
