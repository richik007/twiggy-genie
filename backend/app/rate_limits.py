"""Counts recent events, so nobody can do something (like guess passwords) thousands of times.

shortcut: the counts live in this process's memory. With several server copies each one counts for itself, so the real
limit is a few times higher. Move the counts to Redis if that ever matters.
"""

from collections import defaultdict, deque
from datetime import datetime, timedelta
from threading import Lock

from app import clock

MAX_NAMES_REMEMBERED_BEFORE_CLEANING_UP = 10_000


class LimitOnRecentEvents:
    def __init__(self, max_events: int, minutes_to_remember: float):
        self.max_events = max_events
        self.time_to_remember = timedelta(minutes=minutes_to_remember)
        self.recent_times_for_each_name: defaultdict[str, deque[datetime]] = defaultdict(deque)
        self.one_thread_at_a_time = Lock()

    def is_reached(self, name: str) -> bool:
        with self.one_thread_at_a_time:
            return len(self._drop_old_events_and_return_recent_ones(name)) >= self.max_events

    def record_one(self, name: str) -> None:
        with self.one_thread_at_a_time:
            if len(self.recent_times_for_each_name) > MAX_NAMES_REMEMBERED_BEFORE_CLEANING_UP:
                for known_name in list(self.recent_times_for_each_name):
                    self._drop_old_events_and_return_recent_ones(known_name)
            self.recent_times_for_each_name[name].append(clock.get_current_time_in_utc())

    def forget_everything(self) -> None:
        self.recent_times_for_each_name.clear()

    def _drop_old_events_and_return_recent_ones(self, name: str) -> deque[datetime]:
        recent_times = self.recent_times_for_each_name.get(name, deque())
        oldest_time_that_counts = clock.get_current_time_in_utc() - self.time_to_remember
        while recent_times and recent_times[0] <= oldest_time_that_counts:
            recent_times.popleft()
        if not recent_times:
            self.recent_times_for_each_name.pop(name, None)  # so memory doesn't fill up with names nobody uses
        return recent_times
