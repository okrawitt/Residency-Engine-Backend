"""
test_daily_expander.py – unit tests for app/daily_expander.py

Tests cover:
  - single location on a day
  - multiple locations on the same day (same-day travel)
  - trip crossing midnight (appears in both days, clipped correctly)
  - multi-day stay (e.g. a week in one place)
  - activity segment spanning multiple days
  - empty input
  - get_range_summary includes days with no data
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest

from app.daily_expander import expand_to_days, get_day_summary, get_range_summary


# ─────────────────────────────────────────────────────────────
# Minimal stub for TimelineObject (avoids needing a DB session)
# ─────────────────────────────────────────────────────────────

class _FakeTimelineObject:
    """Mimics the fields daily_expander reads from a TimelineObject ORM row."""
    _id_counter = 0

    def __init__(
        self,
        start: str,
        end: str,
        name: str | None = None,
        address: str | None = None,
        object_type: str = "placeVisit",
        activity_type: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
    ):
        _FakeTimelineObject._id_counter += 1
        self.id             = _FakeTimelineObject._id_counter
        self.start_timestamp = datetime.fromisoformat(start)
        self.end_timestamp   = datetime.fromisoformat(end)
        self.name            = name
        self.address         = address
        self.object_type     = object_type
        self.activity_type   = activity_type
        self.latitude        = latitude
        self.longitude       = longitude


def _place(name: str, start: str, end: str, **kw) -> _FakeTimelineObject:
    return _FakeTimelineObject(start=start, end=end, name=name, object_type="placeVisit", **kw)


def _flight(start: str, end: str, **kw) -> _FakeTimelineObject:
    return _FakeTimelineObject(start=start, end=end, object_type="activitySegment",
                               activity_type="FLYING", **kw)


# ─────────────────────────────────────────────────────────────
# expand_to_days
# ─────────────────────────────────────────────────────────────

class TestExpandToDays:

    def test_single_place_visit_one_day(self):
        objs = [_place("Paris", "2025-06-10T10:00:00", "2025-06-10T18:00:00")]
        result = expand_to_days(objs)

        assert date(2025, 6, 10) in result
        assert len(result) == 1
        intervals = result[date(2025, 6, 10)]
        assert len(intervals) == 1
        assert intervals[0].name == "Paris"

    def test_multiple_locations_same_day(self):
        """NYC → flight → London all within one calendar day (UTC)."""
        objs = [
            _place("New York", "2025-01-10T08:00:00", "2025-01-10T10:00:00"),
            _flight(            "2025-01-10T10:00:00", "2025-01-10T17:00:00"),
            _place("London",    "2025-01-10T17:00:00", "2025-01-10T23:00:00"),
        ]
        result = expand_to_days(objs)

        assert set(result.keys()) == {date(2025, 1, 10)}
        intervals = result[date(2025, 1, 10)]
        assert len(intervals) == 3
        names = [i.name for i in intervals]
        assert names == ["New York", None, "London"]

    def test_trip_crossing_midnight(self):
        """A flight from 23:00 on day 1 to 05:00 on day 2 must appear in both days."""
        objs = [_flight("2025-03-15T23:00:00", "2025-03-16T05:00:00")]
        result = expand_to_days(objs)

        assert date(2025, 3, 15) in result
        assert date(2025, 3, 16) in result

        day1_intervals = result[date(2025, 3, 15)]
        day2_intervals = result[date(2025, 3, 16)]
        assert len(day1_intervals) == 1
        assert len(day2_intervals) == 1

        # Day 1 interval ends at midnight exactly
        assert day1_intervals[0].interval_end == datetime(2025, 3, 15, 23, 59, 59, 999999)
        # Day 2 interval starts at midnight
        assert day2_intervals[0].interval_start == datetime(2025, 3, 16, 0, 0, 0)

    def test_trip_crossing_midnight_clipped_times(self):
        """Verify the clipped start/end are within the day's boundaries."""
        objs = [_place("Transatlantic", "2025-07-04T22:30:00", "2025-07-05T06:15:00")]
        result = expand_to_days(objs)

        d1 = result[date(2025, 7, 4)][0]
        d2 = result[date(2025, 7, 5)][0]

        # Day 1: starts at actual start, ends at day boundary
        assert d1.interval_start == datetime(2025, 7, 4, 22, 30, 0)
        assert d1.interval_end   == datetime(2025, 7, 4, 23, 59, 59, 999999)

        # Day 2: starts at day boundary, ends at actual end
        assert d2.interval_start == datetime(2025, 7, 5, 0, 0, 0)
        assert d2.interval_end   == datetime(2025, 7, 5, 6, 15, 0)

    def test_multi_day_stay(self):
        """A week-long hotel stay should produce 7 day entries."""
        objs = [_place("Hotel Ritz", "2025-09-01T14:00:00", "2025-09-07T11:00:00")]
        result = expand_to_days(objs)

        assert len(result) == 7
        for d in range(1, 8):
            assert date(2025, 9, d) in result

    def test_multi_day_stay_interior_days_span_full_day(self):
        """Interior days of a multi-day stay should span 00:00 – 23:59."""
        objs = [_place("Airbnb", "2025-09-01T14:00:00", "2025-09-03T10:00:00")]
        result = expand_to_days(objs)

        middle = result[date(2025, 9, 2)][0]
        assert middle.interval_start == datetime(2025, 9, 2, 0, 0, 0)
        assert middle.interval_end   == datetime(2025, 9, 2, 23, 59, 59, 999999)

    def test_empty_input_returns_empty_dict(self):
        assert expand_to_days([]) == {}

    def test_skips_objects_with_end_before_start(self):
        class BadObj(_FakeTimelineObject):
            pass
        obj = BadObj("2025-01-01T10:00:00", "2025-01-01T10:00:00")  # zero-duration
        # end == start should be skipped
        result = expand_to_days([obj])
        assert result == {}

    def test_intervals_sorted_by_start_within_day(self):
        """Intervals within a day must be in chronological order."""
        objs = [
            _place("C", "2025-05-20T20:00:00", "2025-05-20T23:00:00"),
            _place("A", "2025-05-20T06:00:00", "2025-05-20T10:00:00"),
            _place("B", "2025-05-20T12:00:00", "2025-05-20T18:00:00"),
        ]
        result = expand_to_days(objs)
        intervals = result[date(2025, 5, 20)]
        names = [i.name for i in intervals]
        assert names == ["A", "B", "C"]

    def test_activity_segment_spans_multiple_days(self):
        """A 3-day cruise should appear in all 3 days."""
        objs = [_flight("2025-11-10T15:00:00", "2025-11-12T09:00:00")]
        result = expand_to_days(objs)
        assert date(2025, 11, 10) in result
        assert date(2025, 11, 11) in result
        assert date(2025, 11, 12) in result

    def test_preserves_coordinates(self):
        objs = [_place("NYC", "2025-01-01T08:00:00", "2025-01-01T18:00:00",
                       latitude=40.7128, longitude=-74.0060)]
        result = expand_to_days(objs)
        interval = result[date(2025, 1, 1)][0]
        assert interval.latitude == 40.7128
        assert interval.longitude == -74.0060

    def test_same_day_travel_brazil_to_usa(self):
        """
        Regression: user flies São Paulo → NYC in one day.
        Both the departure place visit and the flight should appear on
        the same calendar day.
        """
        objs = [
            _place("São Paulo",  "2025-02-14T06:00:00", "2025-02-14T09:00:00",
                   latitude=-23.55, longitude=-46.63),
            _flight(             "2025-02-14T09:30:00", "2025-02-14T21:00:00"),
            _place("New York",   "2025-02-14T21:30:00", "2025-02-14T23:59:00",
                   latitude=40.71, longitude=-74.01),
        ]
        result = expand_to_days(objs)
        assert list(result.keys()) == [date(2025, 2, 14)]
        intervals = result[date(2025, 2, 14)]
        assert len(intervals) == 3
        assert intervals[0].name == "São Paulo"
        assert intervals[-1].name == "New York"


# ─────────────────────────────────────────────────────────────
# get_day_summary
# ─────────────────────────────────────────────────────────────

class TestGetDaySummary:

    def test_returns_correct_date(self):
        objs = [_place("X", "2025-04-01T08:00:00", "2025-04-01T17:00:00")]
        summary = get_day_summary(objs, date(2025, 4, 1))
        assert summary.date == date(2025, 4, 1)

    def test_empty_day_returns_empty_intervals(self):
        summary = get_day_summary([], date(2025, 4, 1))
        assert summary.intervals == []

    def test_only_returns_intervals_for_target_date(self):
        objs = [
            _place("April 1",  "2025-04-01T08:00:00", "2025-04-01T17:00:00"),
            _place("April 2",  "2025-04-02T08:00:00", "2025-04-02T17:00:00"),
        ]
        summary = get_day_summary(objs, date(2025, 4, 1))
        assert len(summary.intervals) == 1
        assert summary.intervals[0].name == "April 1"


# ─────────────────────────────────────────────────────────────
# get_range_summary
# ─────────────────────────────────────────────────────────────

class TestGetRangeSummary:

    def test_includes_all_days_in_range(self):
        summaries = get_range_summary([], date(2025, 1, 1), date(2025, 1, 5))
        assert len(summaries) == 5
        dates = [s.date for s in summaries]
        expected = [date(2025, 1, d) for d in range(1, 6)]
        assert dates == expected

    def test_empty_days_have_empty_intervals(self):
        summaries = get_range_summary([], date(2025, 6, 1), date(2025, 6, 3))
        for s in summaries:
            assert s.intervals == []

    def test_single_day_range(self):
        objs = [_place("Z", "2025-08-15T08:00:00", "2025-08-15T12:00:00")]
        summaries = get_range_summary(objs, date(2025, 8, 15), date(2025, 8, 15))
        assert len(summaries) == 1
        assert len(summaries[0].intervals) == 1

    def test_data_outside_range_not_included(self):
        objs = [
            _place("In Range",  "2025-03-10T08:00:00", "2025-03-10T17:00:00"),
            _place("Out Range", "2025-03-15T08:00:00", "2025-03-15T17:00:00"),
        ]
        summaries = get_range_summary(objs, date(2025, 3, 9), date(2025, 3, 11))
        # 3 days: 9th, 10th, 11th
        assert len(summaries) == 3
        day_10 = next(s for s in summaries if s.date == date(2025, 3, 10))
        assert len(day_10.intervals) == 1
        assert day_10.intervals[0].name == "In Range"

    def test_multi_month_range(self):
        """Range spanning month boundary should work without gaps."""
        objs = [
            _place("Jan 31", "2025-01-31T08:00:00", "2025-01-31T17:00:00"),
            _place("Feb 1",  "2025-02-01T08:00:00", "2025-02-01T17:00:00"),
        ]
        summaries = get_range_summary(objs, date(2025, 1, 31), date(2025, 2, 1))
        assert len(summaries) == 2
        assert summaries[0].intervals[0].name == "Jan 31"
        assert summaries[1].intervals[0].name == "Feb 1"

    def test_midnight_crossing_appears_in_correct_days_within_range(self):
        objs = [_flight("2025-04-10T22:00:00", "2025-04-11T06:00:00")]
        summaries = get_range_summary(objs, date(2025, 4, 10), date(2025, 4, 11))
        day_10 = summaries[0]
        day_11 = summaries[1]
        assert len(day_10.intervals) == 1
        assert len(day_11.intervals) == 1
