"""
test_api.py – end-to-end API tests using FastAPI TestClient + in-memory SQLite.

Tests cover all five endpoints:
  POST /imports/timeline-zip
  GET  /imports
  GET  /timeline/objects
  GET  /timeline/day/{date}
  GET  /timeline/daily-summary
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date

import pytest

from tests.conftest import (
    make_activity_segment,
    make_place_visit,
    make_timeline_json,
    make_zip,
    slh_path,
)


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def upload_zip(client, zip_bytes: bytes, filename: str = "takeout.zip"):
    return client.post(
        "/imports/timeline-zip",
        files={"file": (filename, zip_bytes, "application/zip")},
    )


def _sample_zip() -> bytes:
    """A simple ZIP with one place visit and one flight."""
    data = make_timeline_json([
        make_place_visit(
            "New York", "350 5th Ave, New York, NY",
            407128000, -740060000,
            "2025-03-10T08:00:00", "2025-03-10T14:00:00",
        ),
        make_activity_segment(
            407128000, -740060000,
            515000000, -1250000,
            "2025-03-10T15:00:00", "2025-03-10T23:00:00",
            activity_type="FLYING",
        ),
    ])
    return make_zip({slh_path(2025, "march"): data})


# ─────────────────────────────────────────────────────────────
# POST /imports/timeline-zip
# ─────────────────────────────────────────────────────────────

class TestUploadTimelineZip:

    def test_successful_upload_returns_201(self, api_client):
        resp = upload_zip(api_client, _sample_zip())
        assert resp.status_code == 201

    def test_response_body_has_expected_fields(self, api_client):
        resp = upload_zip(api_client, _sample_zip())
        body = resp.json()
        assert "id" in body
        assert "filename" in body
        assert "record_count" in body
        assert "status" in body
        assert "file_hash" in body
        assert body["status"] == "done"

    def test_record_count_matches_objects(self, api_client):
        resp = upload_zip(api_client, _sample_zip())
        assert resp.json()["record_count"] == 2

    def test_duplicate_upload_returns_409(self, api_client):
        zip_bytes = _sample_zip()
        r1 = upload_zip(api_client, zip_bytes)
        assert r1.status_code == 201
        r2 = upload_zip(api_client, zip_bytes)
        assert r2.status_code == 409
        assert "already been imported" in r2.json()["detail"]

    def test_non_zip_file_rejected_with_422(self, api_client):
        resp = api_client.post(
            "/imports/timeline-zip",
            files={"file": ("data.json", b'{"foo": 1}', "application/json")},
        )
        assert resp.status_code == 422

    def test_zip_without_semantic_history_returns_422(self, api_client):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("Takeout/Location History/Records.json", "{}")
        resp = upload_zip(api_client, buf.getvalue())
        assert resp.status_code == 422
        assert "Semantic Location History" in resp.json()["detail"]

    def test_multiple_monthly_files_all_ingested(self, api_client):
        jan = make_timeline_json([
            make_place_visit("Paris", "France", 487000000, 22000000,
                             "2025-01-05T08:00:00", "2025-01-05T17:00:00"),
        ])
        feb = make_timeline_json([
            make_place_visit("London", "UK", 515000000, -1000000,
                             "2025-02-10T09:00:00", "2025-02-10T18:00:00"),
            make_activity_segment(515000000, -1000000, 407128000, -740060000,
                                  "2025-02-28T07:00:00", "2025-02-28T15:00:00"),
        ])
        zip_bytes = make_zip({
            slh_path(2025, "january"): jan,
            slh_path(2025, "february"): feb,
        })
        resp = upload_zip(api_client, zip_bytes)
        assert resp.status_code == 201
        assert resp.json()["record_count"] == 3


# ─────────────────────────────────────────────────────────────
# GET /imports
# ─────────────────────────────────────────────────────────────

class TestListImports:

    def test_empty_returns_empty_list(self, api_client):
        resp = api_client.get("/imports")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_returns_uploaded_imports(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/imports")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["filename"] == "takeout.zip"

    def test_multiple_imports_listed(self, api_client):
        zip1 = make_zip({slh_path(2025, "january"): make_timeline_json([
            make_place_visit("A", "AA", 0, 0, "2025-01-01T00:00:00", "2025-01-01T01:00:00")
        ])})
        zip2 = make_zip({slh_path(2025, "february"): make_timeline_json([
            make_place_visit("B", "BB", 1, 1, "2025-02-01T00:00:00", "2025-02-01T01:00:00")
        ])})
        upload_zip(api_client, zip1, "a.zip")
        upload_zip(api_client, zip2, "b.zip")

        resp = api_client.get("/imports")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    def test_pagination_offset_limit(self, api_client):
        for i in range(3):
            d = make_timeline_json([
                make_place_visit(f"Place{i}", "X", i * 100, 0,
                                 f"2025-0{i+1}-01T00:00:00", f"2025-0{i+1}-01T01:00:00")
            ])
            upload_zip(api_client, make_zip({slh_path(2025, ["jan", "feb", "mar"][i]): d}),
                       f"file{i}.zip")

        resp = api_client.get("/imports?limit=2&offset=0")
        assert len(resp.json()) == 2

        resp2 = api_client.get("/imports?limit=2&offset=2")
        assert len(resp2.json()) == 1


# ─────────────────────────────────────────────────────────────
# GET /timeline/objects
# ─────────────────────────────────────────────────────────────

class TestListTimelineObjects:

    def test_empty_database_returns_empty(self, api_client):
        resp = api_client.get("/timeline/objects")
        assert resp.status_code == 200
        assert resp.json()["items"] == []
        assert resp.json()["total"] == 0

    def test_returns_objects_after_upload(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/objects")
        body = resp.json()
        assert body["total"] == 2
        assert len(body["items"]) == 2

    def test_filter_by_object_type_place_visit(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/objects?object_type=placeVisit")
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["object_type"] == "placeVisit"

    def test_filter_by_object_type_activity_segment(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/objects?object_type=activitySegment")
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["object_type"] == "activitySegment"

    def test_filter_by_import_id(self, api_client):
        zip1 = make_zip({slh_path(2025, "april"): make_timeline_json([
            make_place_visit("X", "X", 0, 0, "2025-04-01T00:00:00", "2025-04-01T01:00:00")
        ])})
        zip2 = make_zip({slh_path(2025, "may"): make_timeline_json([
            make_place_visit("Y", "Y", 1, 1, "2025-05-01T00:00:00", "2025-05-01T01:00:00"),
            make_place_visit("Z", "Z", 2, 2, "2025-05-02T00:00:00", "2025-05-02T01:00:00"),
        ])})
        r1 = upload_zip(api_client, zip1, "a.zip").json()
        upload_zip(api_client, zip2, "b.zip")

        resp = api_client.get(f"/timeline/objects?import_id={r1['id']}")
        assert resp.json()["total"] == 1

    def test_pagination_works(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/objects?limit=1&offset=0")
        body = resp.json()
        assert body["total"] == 2  # total stays 2
        assert len(body["items"]) == 1

    def test_items_have_expected_fields(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/objects?object_type=placeVisit")
        item = resp.json()["items"][0]
        for field in ("id", "import_id", "source_file", "object_type",
                      "start_timestamp", "end_timestamp", "latitude", "longitude", "name"):
            assert field in item


# ─────────────────────────────────────────────────────────────
# GET /timeline/day/{date}
# ─────────────────────────────────────────────────────────────

class TestGetDay:

    def test_day_with_no_data_returns_empty_intervals(self, api_client):
        resp = api_client.get("/timeline/day/2025-01-01")
        assert resp.status_code == 200
        body = resp.json()
        assert body["date"] == "2025-01-01"
        assert body["intervals"] == []

    def test_day_with_data_returns_intervals(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/day/2025-03-10")
        assert resp.status_code == 200
        body = resp.json()
        assert body["date"] == "2025-03-10"
        assert len(body["intervals"]) == 2

    def test_interval_fields_present(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/day/2025-03-10")
        interval = resp.json()["intervals"][0]
        for field in ("object_id", "object_type", "interval_start", "interval_end"):
            assert field in interval

    def test_same_day_travel_multiple_intervals(self, api_client):
        """NYC → flight → arrival, all UTC March 10. Expect 2 intervals."""
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/day/2025-03-10")
        assert len(resp.json()["intervals"]) == 2

    def test_midnight_crossing_appears_in_both_days(self, api_client):
        data = make_timeline_json([
            make_activity_segment(
                407128000, -740060000,
                515000000, -1250000,
                "2025-06-20T22:00:00",
                "2025-06-21T08:00:00",
                activity_type="FLYING",
            )
        ])
        upload_zip(api_client, make_zip({slh_path(2025, "june"): data}))

        day20 = api_client.get("/timeline/day/2025-06-20").json()
        day21 = api_client.get("/timeline/day/2025-06-21").json()

        assert len(day20["intervals"]) == 1
        assert len(day21["intervals"]) == 1

    def test_invalid_date_format_returns_422(self, api_client):
        resp = api_client.get("/timeline/day/not-a-date")
        assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────
# GET /timeline/daily-summary
# ─────────────────────────────────────────────────────────────

class TestDailySummary:

    def test_returns_correct_date_range(self, api_client):
        resp = api_client.get("/timeline/daily-summary?start=2025-01-01&end=2025-01-05")
        assert resp.status_code == 200
        body = resp.json()
        assert body["start_date"] == "2025-01-01"
        assert body["end_date"] == "2025-01-05"
        assert len(body["days"]) == 5

    def test_empty_days_included_with_empty_intervals(self, api_client):
        resp = api_client.get("/timeline/daily-summary?start=2025-04-01&end=2025-04-03")
        days = resp.json()["days"]
        assert len(days) == 3
        for day in days:
            assert day["intervals"] == []

    def test_data_appears_in_correct_days(self, api_client):
        upload_zip(api_client, _sample_zip())  # data is on 2025-03-10
        resp = api_client.get("/timeline/daily-summary?start=2025-03-09&end=2025-03-11")
        days = resp.json()["days"]
        assert len(days) == 3

        # Only March 10 should have intervals
        march_9  = next(d for d in days if d["date"] == "2025-03-09")
        march_10 = next(d for d in days if d["date"] == "2025-03-10")
        march_11 = next(d for d in days if d["date"] == "2025-03-11")

        assert march_9["intervals"] == []
        assert len(march_10["intervals"]) == 2
        assert march_11["intervals"] == []

    def test_end_before_start_returns_422(self, api_client):
        resp = api_client.get("/timeline/daily-summary?start=2025-06-10&end=2025-06-05")
        assert resp.status_code == 422

    def test_range_too_large_returns_422(self, api_client):
        resp = api_client.get("/timeline/daily-summary?start=2020-01-01&end=2025-12-31")
        assert resp.status_code == 422

    def test_single_day_range(self, api_client):
        upload_zip(api_client, _sample_zip())
        resp = api_client.get("/timeline/daily-summary?start=2025-03-10&end=2025-03-10")
        body = resp.json()
        assert len(body["days"]) == 1
        assert len(body["days"][0]["intervals"]) == 2

    def test_multi_month_range_spanning_files(self, api_client):
        jan = make_timeline_json([
            make_place_visit("Amsterdam", "NL", 524000000, 48000000,
                             "2025-01-20T10:00:00", "2025-01-20T18:00:00"),
        ])
        feb = make_timeline_json([
            make_place_visit("Berlin", "DE", 525000000, 134000000,
                             "2025-02-14T09:00:00", "2025-02-14T17:00:00"),
        ])
        upload_zip(api_client, make_zip({
            slh_path(2025, "january"): jan,
            slh_path(2025, "february"): feb,
        }))
        resp = api_client.get("/timeline/daily-summary?start=2025-01-20&end=2025-02-14")
        days = resp.json()["days"]
        jan_20 = next(d for d in days if d["date"] == "2025-01-20")
        feb_14 = next(d for d in days if d["date"] == "2025-02-14")
        assert len(jan_20["intervals"]) == 1
        assert len(feb_14["intervals"]) == 1
        assert jan_20["intervals"][0]["name"] == "Amsterdam"
        assert feb_14["intervals"][0]["name"] == "Berlin"

    def test_missing_start_param_returns_422(self, api_client):
        resp = api_client.get("/timeline/daily-summary?end=2025-06-01")
        assert resp.status_code == 422

    def test_missing_end_param_returns_422(self, api_client):
        resp = api_client.get("/timeline/daily-summary?start=2025-06-01")
        assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────
# GET /health
# ─────────────────────────────────────────────────────────────

class TestHealth:
    def test_health_ok(self, api_client):
        resp = api_client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
