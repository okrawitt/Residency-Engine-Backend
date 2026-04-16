"""
daily_expander.py
─────────────────
Converts raw TimelineObject rows into day-by-day interval views.

Key rules:
  - A timeline object that spans multiple days is "clipped" to each day it
    touches, producing one DayInterval per calendar day.
  - All times are treated as UTC (the storage format). Callers can handle
    timezone conversion above this layer.
  - Multiple objects on the same day are returned in chronological order.
  - This module is stateless: it works on Python objects, not the DB
    directly, so it is fully unit-testable without a database.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, time
from typing import Iterable

from app.models import TimelineObject
from app.schemas import DayInterval, DaySummary


# ─────────────────────────────────────────────────────────────
# Core expansion logic
# ─────────────────────────────────────────────────────────────

def _day_boundaries(d: date) -> tuple[datetime, datetime]:
    """Return UTC midnight start and end for a calendar date."""
    start = datetime.combine(d, time.min)   # 00:00:00
    end   = datetime.combine(d, time.max)   # 23:59:59.999999
    return start, end


def expand_to_days(objects: Iterable[TimelineObject]) -> dict[date, list[DayInterval]]:
    """
    Expand an iterable of TimelineObject ORM instances into a dict mapping
    each calendar date to an ordered list of DayInterval items.

    A single timeline object that spans N days contributes N intervals
    (one per day, clipped to that day's boundaries).
    """
    day_map: dict[date, list[DayInterval]] = defaultdict(list)

    for obj in objects:
        # Guard: skip objects with invalid timestamps
        if obj.start_timestamp is None or obj.end_timestamp is None:
            continue
        if obj.end_timestamp <= obj.start_timestamp:
            continue

        start_date = obj.start_timestamp.date()
        end_date   = obj.end_timestamp.date()

        current = start_date
        while current <= end_date:
            day_start, day_end = _day_boundaries(current)

            # Clip the interval to this day's window
            clipped_start = max(obj.start_timestamp, day_start)
            clipped_end   = min(obj.end_timestamp,   day_end)

            if clipped_start < clipped_end:  # non-empty after clipping
                interval = DayInterval(
                    object_id=obj.id,
                    object_type=obj.object_type,
                    name=obj.name,
                    address=obj.address,
                    activity_type=obj.activity_type,
                    latitude=obj.latitude,
                    longitude=obj.longitude,
                    end_latitude=getattr(obj, "end_latitude", None),
                    end_longitude=getattr(obj, "end_longitude", None),
                    interval_start=clipped_start,
                    interval_end=clipped_end,
                )
                day_map[current].append(interval)

            current += timedelta(days=1)

    # Sort each day's intervals by start time
    for intervals in day_map.values():
        intervals.sort(key=lambda i: i.interval_start)

    return dict(day_map)


# ─────────────────────────────────────────────────────────────
# Higher-level helpers used by the API routers
# ─────────────────────────────────────────────────────────────

def get_day_summary(objects: Iterable[TimelineObject], target_date: date) -> DaySummary:
    """
    Return the DaySummary for a single calendar day from a collection of
    TimelineObject instances.
    """
    day_map = expand_to_days(objects)
    intervals = day_map.get(target_date, [])
    return DaySummary(date=target_date, intervals=intervals)


def get_range_summary(
    objects: Iterable[TimelineObject],
    start_date: date,
    end_date: date,
) -> list[DaySummary]:
    """
    Return DaySummary for every calendar day in [start_date, end_date],
    even if a day has no intervals (empty list).
    """
    day_map = expand_to_days(objects)

    summaries: list[DaySummary] = []
    current = start_date
    while current <= end_date:
        summaries.append(DaySummary(date=current, intervals=day_map.get(current, [])))
        current += timedelta(days=1)

    return summaries
