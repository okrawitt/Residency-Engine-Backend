"""
test_parser.py – unit tests for app/parser.py

Tests cover:
  - placeVisit extraction
  - activitySegment extraction
  - multi-file ZIPs (combining multiple months)
  - empty/malformed entries are skipped gracefully
  - ZIP without semantic location history raises ValueError
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from app.parser import parse_zip, parse_json_file
from tests.conftest import (
    make_place_visit,
    make_activity_segment,
    make_timeline_json,
    make_zip,
    slh_path,
)


class TestParseJsonFile:
    """Tests for parse_json_file() – pure dict → ParsedTimelineObject list."""

    def test_parses_place_visit(self):
        data = make_timeline_json([
            make_place_visit(
                name="Eiffel Tower",
                address="Champ de Mars, 5 Av. Anatole France, Paris",
                lat_e7=487583500,
                lon_e7=22944900,
                start="2025-06-10T10:00:00",
                end="2025-06-10T12:00:00",
            )
        ])
        results = parse_json_file(data, source_file="test.json")

        assert len(results) == 1
        obj = results[0]
        assert obj.object_type == "placeVisit"
        assert obj.name == "Eiffel Tower"
        assert obj.address == "Champ de Mars, 5 Av. Anatole France, Paris"
        assert abs(obj.latitude - 48.7583500) < 1e-6
        assert abs(obj.longitude - 2.29449) < 1e-6
        assert obj.end_latitude is None
        assert obj.activity_type is None
        assert obj.source_file == "test.json"

    def test_parses_activity_segment(self):
        data = make_timeline_json([
            make_activity_segment(
                start_lat_e7=407128000,
                start_lon_e7=-740059700,
                end_lat_e7=485852000,
                end_lon_e7=24444400,
                start="2025-06-01T08:00:00",
                end="2025-06-01T18:00:00",
                activity_type="FLYING",
            )
        ])
        results = parse_json_file(data)

        assert len(results) == 1
        obj = results[0]
        assert obj.object_type == "activitySegment"
        assert obj.activity_type == "FLYING"
        assert abs(obj.latitude - 40.7128) < 1e-4       # NYC lat
        assert abs(obj.longitude - (-74.00597)) < 1e-4  # NYC lon
        assert abs(obj.end_latitude - 48.5852) < 1e-4   # Paris lat
        assert obj.name is None
        assert obj.address is None

    def test_parses_mixed_types(self):
        data = make_timeline_json([
            make_place_visit("Hotel", "123 Main St", 400000000, 200000000,
                             "2025-03-01T10:00:00", "2025-03-01T11:00:00"),
            make_activity_segment(400000000, 200000000, 510000000, 0,
                                  "2025-03-01T11:00:00", "2025-03-01T13:00:00"),
            make_place_visit("Airport", "JFK Rd", 405000000, -738000000,
                             "2025-03-01T14:00:00", "2025-03-01T16:00:00"),
        ])
        results = parse_json_file(data)
        assert len(results) == 3
        types = [r.object_type for r in results]
        assert types == ["placeVisit", "activitySegment", "placeVisit"]

    def test_skips_unknown_object_types(self):
        data = {"timelineObjects": [{"unknownType": {"foo": "bar"}}]}
        results = parse_json_file(data)
        assert results == []

    def test_skips_entries_missing_timestamps(self):
        data = {
            "timelineObjects": [
                {
                    "placeVisit": {
                        "location": {"latitudeE7": 400000000, "longitudeE7": 0, "name": "X"},
                        "duration": {"startTimestamp": None, "endTimestamp": None},
                    }
                }
            ]
        }
        results = parse_json_file(data)
        assert results == []

    def test_empty_timeline_objects(self):
        results = parse_json_file({"timelineObjects": []})
        assert results == []

    def test_missing_timeline_objects_key(self):
        results = parse_json_file({})
        assert results == []

    def test_timestamps_are_naive_utc(self):
        """Stored timestamps must be naive (no tzinfo) representing UTC."""
        data = make_timeline_json([
            make_place_visit("X", "Y", 0, 0, "2025-01-01T00:00:00", "2025-01-01T01:00:00")
        ])
        obj = parse_json_file(data)[0]
        assert obj.start_timestamp.tzinfo is None
        assert obj.end_timestamp.tzinfo is None


class TestParseZip:
    """Tests for parse_zip() – bytes → list of ParsedTimelineObject."""

    def test_parses_single_month_zip(self):
        data = make_timeline_json([
            make_place_visit("NYC", "New York", 407128000, -740060000,
                             "2025-01-05T09:00:00", "2025-01-05T17:00:00"),
        ])
        zip_bytes = make_zip({slh_path(2025, "january"): data})
        results = list(parse_zip(zip_bytes))
        assert len(results) == 1
        assert results[0].name == "NYC"

    def test_combines_multiple_monthly_files(self):
        """Objects from different months are all returned (no month-boundary filtering)."""
        jan = make_timeline_json([
            make_place_visit("Paris", "France", 487583500, 22944900,
                             "2025-01-10T08:00:00", "2025-01-10T20:00:00"),
        ])
        feb = make_timeline_json([
            make_place_visit("London", "UK", 515000000, -1250000,
                             "2025-02-14T10:00:00", "2025-02-14T18:00:00"),
        ])
        mar = make_timeline_json([
            make_activity_segment(515000000, -1250000, 407128000, -740060000,
                                  "2025-03-01T07:00:00", "2025-03-01T15:00:00"),
        ])
        zip_bytes = make_zip({
            slh_path(2025, "january"): jan,
            slh_path(2025, "february"): feb,
            slh_path(2025, "march"): mar,
        })
        results = list(parse_zip(zip_bytes))
        assert len(results) == 3
        names = {r.name for r in results}
        assert "Paris" in names
        assert "London" in names

    def test_ignores_non_semantic_files(self):
        """Records.json and Settings.json inside the ZIP must be ignored."""
        semantic = make_timeline_json([
            make_place_visit("Berlin", "Germany", 525000000, 134000000,
                             "2025-04-01T09:00:00", "2025-04-01T12:00:00"),
        ])
        zip_bytes = make_zip({
            slh_path(2025, "april"): semantic,
            "Takeout/Location History/Records.json": {"locations": [{"foo": "bar"}]},
            "Takeout/Location History/Settings.json": {"settings": {}},
        })
        results = list(parse_zip(zip_bytes))
        assert len(results) == 1
        assert results[0].name == "Berlin"

    def test_raises_value_error_if_no_semantic_files(self):
        zip_bytes = make_zip({
            "Takeout/Location History/Records.json": {"locations": []},
        })
        with pytest.raises(ValueError, match="No Semantic Location History"):
            list(parse_zip(zip_bytes))

    def test_raises_bad_zip_file_for_invalid_bytes(self):
        with pytest.raises(Exception):  # zipfile.BadZipFile
            list(parse_zip(b"this is not a zip file"))

    def test_source_file_is_zip_entry_path(self):
        path = slh_path(2025, "june")
        data = make_timeline_json([
            make_place_visit("X", "Y", 0, 0, "2025-06-01T00:00:00", "2025-06-01T01:00:00")
        ])
        zip_bytes = make_zip({path: data})
        results = list(parse_zip(zip_bytes))
        assert results[0].source_file == path

    def test_alternate_path_format_timeline(self):
        """Some Takeout exports use 'Location History (Timeline)' folder name."""
        data = make_timeline_json([
            make_place_visit("Tokyo", "Japan", 356900000, 1396900000,
                             "2025-07-01T09:00:00", "2025-07-01T10:00:00"),
        ])
        alt_path = (
            "Takeout/Location History (Timeline)/Semantic Location History"
            "/2025/2025_JULY.json"
        )
        zip_bytes = make_zip({alt_path: data})
        results = list(parse_zip(zip_bytes))
        assert len(results) == 1
        assert results[0].name == "Tokyo"

    def test_skips_malformed_json_files_gracefully(self):
        """A corrupt JSON file should not abort the whole import."""
        good = make_timeline_json([
            make_place_visit("Rome", "Italy", 418942000, 125027000,
                             "2025-08-01T10:00:00", "2025-08-01T11:00:00"),
        ])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(slh_path(2025, "august"), json.dumps(good))
            zf.writestr(slh_path(2025, "september"), "{ this is : not valid json }")
        results = list(parse_zip(buf.getvalue()))
        assert len(results) == 1
        assert results[0].name == "Rome"
