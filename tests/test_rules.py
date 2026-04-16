"""
tests/test_rules.py
────────────────────
Tests for the tax-rules layer:

  - NY split-day counting
  - NY full-day counting
  - NY no-presence (not counted)
  - US Federal counting with split day
  - MA provisional placeholder counting
  - UK provisional counting
  - Rules version selection (active vs pinned)
  - Monthly breakdown generation
  - Day-level explanation text
  - Geo-classifier (keyword and bounding-box detection)
  - Registry: list, register, set_active
  - API: POST /rules/evaluate
  - API: GET /rules/jurisdictions
  - API: GET /rules/jurisdictions/{jx}/{year}
  - API: GET /rules/day/{date}
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.rules.evaluator import evaluate, evaluate_day_all_jurisdictions
from app.rules.geo_classifier import classify_day, duration_seconds
from app.rules.models import CountingMethod, DayEvaluation, RuleSetDefinition
from app.rules.registry import _RuleRegistry, registry
from app.schemas import DayInterval, DaySummary

from tests.conftest import (
    make_activity_segment,
    make_place_visit,
    make_timeline_json,
    make_zip,
    slh_path,
)


# ─────────────────────────────────────────────────────────────
# Helpers – build DaySummary objects without a database
# ─────────────────────────────────────────────────────────────

def _interval(
    name: str | None = None,
    address: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    start: str = "2025-06-10T08:00:00",
    end: str   = "2025-06-10T20:00:00",
    object_type: str = "placeVisit",
    activity_type: str | None = None,
    end_lat: float | None = None,
    end_lon: float | None = None,
) -> DayInterval:
    return DayInterval(
        object_id=1,
        object_type=object_type,
        name=name,
        address=address,
        latitude=lat,
        longitude=lon,
        end_latitude=end_lat,
        end_longitude=end_lon,
        activity_type=activity_type,
        interval_start=datetime.fromisoformat(start),
        interval_end=datetime.fromisoformat(end),
    )


def _day(d: date, *intervals: DayInterval) -> DaySummary:
    return DaySummary(date=d, intervals=list(intervals))


def _ruleset(jx: str, year: int = 2025, version: str | None = None) -> RuleSetDefinition:
    return registry.get_ruleset(jx, year, version)


# ─────────────────────────────────────────────────────────────
# Geo-classifier tests
# ─────────────────────────────────────────────────────────────

class TestGeoClassifier:

    def test_ny_detected_by_address_abbreviation(self):
        iv = _interval(address="350 5th Ave, New York, NY 10118")
        result = classify_day([iv])
        assert "NY" in result
        assert "US" in result   # NY implies US

    def test_ny_detected_by_city_name(self):
        iv = _interval(name="Empire State Building", address="Midtown Manhattan, New York")
        result = classify_day([iv])
        assert "NY" in result

    def test_ny_detected_by_borough(self):
        for borough in ("Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"):
            iv = _interval(name=f"Park in {borough}")
            result = classify_day([iv])
            assert "NY" in result, f"Failed for borough: {borough}"

    def test_ny_detected_by_coordinates(self):
        # Times Square, NYC
        iv = _interval(lat=40.758, lon=-73.985)
        result = classify_day([iv])
        assert "NY" in result

    def test_ma_detected_by_address(self):
        iv = _interval(address="1 Main St, Boston, MA 02101")
        result = classify_day([iv])
        assert "MA" in result
        assert "US" in result

    def test_ma_detected_by_coordinates(self):
        iv = _interval(lat=42.36, lon=-71.06)  # Boston
        result = classify_day([iv])
        assert "MA" in result

    def test_uk_detected_by_keyword(self):
        iv = _interval(name="Heathrow Airport", address="London, England, UK")
        result = classify_day([iv])
        assert "UK" in result

    def test_uk_detected_by_coordinates(self):
        iv = _interval(lat=51.5074, lon=-0.1278)  # London
        result = classify_day([iv])
        assert "UK" in result

    def test_us_detected_directly(self):
        iv = _interval(address="Chicago, Illinois, United States")
        result = classify_day([iv])
        assert "US" in result

    def test_empty_intervals_returns_empty(self):
        assert classify_day([]) == {}

    def test_no_match_returns_empty(self):
        iv = _interval(name="Unknown Location")
        result = classify_day([iv])
        assert result == {}

    def test_split_day_multiple_jurisdictions(self):
        """NYC + London intervals → both NY/US and UK detected."""
        iv_ny = _interval(address="Manhattan, New York, NY", start="2025-06-10T08:00:00", end="2025-06-10T12:00:00")
        iv_uk = _interval(name="Heathrow", address="London, England", start="2025-06-10T14:00:00", end="2025-06-10T22:00:00")
        result = classify_day([iv_ny, iv_uk])
        assert "NY" in result
        assert "UK" in result
        assert "US" in result

    def test_duration_seconds(self):
        iv = _interval(start="2025-06-10T08:00:00", end="2025-06-10T10:00:00")
        assert duration_seconds([iv]) == 7200  # 2 hours


# ─────────────────────────────────────────────────────────────
# NY evaluator tests
# ─────────────────────────────────────────────────────────────

class TestNYRules:

    def test_ny_full_day_counted(self):
        day = _day(
            date(2025, 6, 10),
            _interval(address="Manhattan, New York, NY 10001"),
        )
        result = evaluate([day], _ruleset("NY"))
        assert result.total_days == 1
        assert date(2025, 6, 10) in result.counted_dates
        assert result.split_days_count == 0

    def test_ny_full_day_explanation(self):
        day = _day(date(2025, 6, 10), _interval(address="New York, NY"))
        result = evaluate([day], _ruleset("NY"))
        ev = result.day_evaluations[0]
        assert ev.counted is True
        assert "New York presence" in ev.explanation

    def test_ny_split_day_counted(self):
        """A day with NY morning + UK evening should be counted and flagged as split."""
        day = _day(
            date(2025, 6, 10),
            _interval(address="Times Square, New York, NY", start="2025-06-10T08:00:00", end="2025-06-10T12:00:00"),
            _interval(name="Heathrow Airport", address="London, England, UK", start="2025-06-10T18:00:00", end="2025-06-10T23:00:00"),
        )
        result = evaluate([day], _ruleset("NY"))
        assert result.total_days == 1
        assert result.split_days_count == 1
        ev = result.day_evaluations[0]
        assert ev.counted is True
        assert ev.is_split_day is True
        assert "split day" in ev.explanation.lower()

    def test_ny_no_presence_not_counted(self):
        day = _day(date(2025, 6, 10), _interval(name="Coffee Shop", address="Boston, MA 02101"))
        result = evaluate([day], _ruleset("NY"))
        assert result.total_days == 0
        ev = result.day_evaluations[0]
        assert ev.counted is False
        assert "No New York presence" in ev.explanation

    def test_ny_empty_day_not_counted(self):
        day = _day(date(2025, 6, 10))  # no intervals
        result = evaluate([day], _ruleset("NY"))
        assert result.total_days == 0

    def test_ny_multiple_days(self):
        days = [
            _day(date(2025, 1, 5), _interval(address="Manhattan, NY 10001")),
            _day(date(2025, 1, 6)),                                             # empty
            _day(date(2025, 1, 7), _interval(address="Brooklyn, New York, NY")),
            _day(date(2025, 1, 8), _interval(name="London Heathrow")),          # not NY
        ]
        result = evaluate(days, _ruleset("NY"))
        assert result.total_days == 2
        assert date(2025, 1, 5) in result.counted_dates
        assert date(2025, 1, 7) in result.counted_dates
        assert date(2025, 1, 8) not in result.counted_dates

    def test_ny_duration_in_jurisdiction(self):
        day = _day(
            date(2025, 6, 10),
            _interval(
                address="New York, NY",
                start="2025-06-10T08:00:00",
                end="2025-06-10T16:00:00",
            ),
        )
        result = evaluate([day], _ruleset("NY"))
        ev = result.day_evaluations[0]
        assert ev.duration_in_jurisdiction_seconds == 8 * 3600


# ─────────────────────────────────────────────────────────────
# US Federal tests
# ─────────────────────────────────────────────────────────────

class TestUSFederalRules:

    def test_us_day_counted(self):
        day = _day(date(2025, 3, 15), _interval(address="Chicago, IL 60601"))
        result = evaluate([day], _ruleset("US_FEDERAL"))
        assert result.total_days == 1

    def test_us_split_day_counted(self):
        """UK → US flight; US presence on arrival counts."""
        day = _day(
            date(2025, 5, 1),
            _interval(address="London, England, UK", start="2025-05-01T00:00:00", end="2025-05-01T10:00:00"),
            _interval(address="JFK Airport, Queens, New York, NY", start="2025-05-01T15:00:00", end="2025-05-01T23:59:00"),
        )
        result = evaluate([day], _ruleset("US_FEDERAL"))
        assert result.total_days == 1
        assert result.split_days_count == 1
        ev = result.day_evaluations[0]
        assert ev.is_split_day is True
        assert "split day" in ev.explanation.lower()
        assert "Substantial Presence" in ev.explanation

    def test_us_not_counted_abroad(self):
        day = _day(date(2025, 6, 1), _interval(name="Paris CDG", address="Paris, France"))
        result = evaluate([day], _ruleset("US_FEDERAL"))
        assert result.total_days == 0

    def test_us_explanation_text(self):
        day = _day(date(2025, 1, 1), _interval(address="New York, NY 10001"))
        result = evaluate([day], _ruleset("US_FEDERAL"))
        ev = result.day_evaluations[0]
        assert "Substantial Presence Test" in ev.explanation or "United States presence" in ev.explanation


# ─────────────────────────────────────────────────────────────
# MA tests
# ─────────────────────────────────────────────────────────────

class TestMARules:

    def test_ma_counted(self):
        day = _day(date(2025, 9, 1), _interval(address="1 Main St, Boston, MA 02101"))
        result = evaluate([day], _ruleset("MA"))
        assert result.total_days == 1

    def test_ma_not_counted_outside(self):
        day = _day(date(2025, 9, 1), _interval(address="New York, NY"))
        result = evaluate([day], _ruleset("MA"))
        assert result.total_days == 0

    def test_ma_provisional_flag(self):
        info = _ruleset("MA").to_info()
        assert info.provisional is True

    def test_ma_explanation_contains_provisional(self):
        day = _day(date(2025, 9, 1), _interval(address="Cambridge, MA 02139"))
        result = evaluate([day], _ruleset("MA"))
        ev = result.day_evaluations[0]
        assert "PROVISIONAL" in ev.explanation


# ─────────────────────────────────────────────────────────────
# UK tests
# ─────────────────────────────────────────────────────────────

class TestUKRules:

    def test_uk_counted(self):
        day = _day(date(2025, 7, 4), _interval(name="Mayfair Hotel", address="London, England, UK"))
        result = evaluate([day], _ruleset("UK"))
        assert result.total_days == 1

    def test_uk_provisional_flag(self):
        assert _ruleset("UK").provisional is True

    def test_uk_not_counted_outside(self):
        day = _day(date(2025, 7, 4), _interval(address="Times Square, New York, NY"))
        result = evaluate([day], _ruleset("UK"))
        assert result.total_days == 0


# ─────────────────────────────────────────────────────────────
# Monthly breakdown tests
# ─────────────────────────────────────────────────────────────

class TestMonthlyBreakdown:

    def test_breakdown_single_month(self):
        days = [
            _day(date(2025, 1, d), _interval(address="Manhattan, New York, NY"))
            for d in (5, 10, 15, 20, 25)
        ]
        result = evaluate(days, _ruleset("NY"))
        assert len(result.monthly_breakdown) == 1
        mb = result.monthly_breakdown[0]
        assert mb.year == 2025
        assert mb.month == 1
        assert mb.days_counted == 5

    def test_breakdown_multiple_months(self):
        days = [
            _day(date(2025, 1, 10), _interval(address="New York, NY")),
            _day(date(2025, 2, 14), _interval(address="Brooklyn, NY")),
            _day(date(2025, 3, 1),  _interval(address="Queens, New York, NY")),
        ]
        result = evaluate(days, _ruleset("NY"))
        assert len(result.monthly_breakdown) == 3
        months = [(mb.year, mb.month) for mb in result.monthly_breakdown]
        assert (2025, 1) in months
        assert (2025, 2) in months
        assert (2025, 3) in months

    def test_breakdown_excludes_non_counted_months(self):
        """Months where no days were counted should not appear in breakdown."""
        days = [
            _day(date(2025, 1, 1), _interval(address="New York, NY")),
            _day(date(2025, 2, 1)),  # no intervals → not counted
        ]
        result = evaluate(days, _ruleset("NY"))
        months = [(mb.year, mb.month) for mb in result.monthly_breakdown]
        assert (2025, 1) in months
        assert (2025, 2) not in months

    def test_breakdown_dates_list(self):
        days = [
            _day(date(2025, 6, 1), _interval(address="New York, NY")),
            _day(date(2025, 6, 2), _interval(address="Manhattan, NY")),
            _day(date(2025, 6, 3)),  # not counted
        ]
        result = evaluate(days, _ruleset("NY"))
        mb = result.monthly_breakdown[0]
        assert date(2025, 6, 1) in mb.dates
        assert date(2025, 6, 2) in mb.dates
        assert date(2025, 6, 3) not in mb.dates


# ─────────────────────────────────────────────────────────────
# Rules version tests
# ─────────────────────────────────────────────────────────────

class TestRulesVersioning:

    def test_get_active_version(self):
        defn = registry.get_ruleset("NY", 2025)
        assert defn.is_active is True
        assert defn.rules_version == "v1"

    def test_pin_to_specific_version(self):
        defn = registry.get_ruleset("NY", 2025, "v1")
        assert defn.rules_version == "v1"

    def test_unknown_version_raises(self):
        with pytest.raises(KeyError, match="v99"):
            registry.get_ruleset("NY", 2025, "v99")

    def test_unknown_jurisdiction_raises(self):
        with pytest.raises(KeyError):
            registry.get_ruleset("UNKNOWN_JX", 2025)

    def test_set_active_changes_active_version(self):
        """Register a v2, promote it, verify it becomes the active one."""
        fresh_registry = _RuleRegistry()

        from app.rules.jurisdictions import ny
        defn_v1 = ny.build_ruleset(2099, is_active=True)
        defn_v2 = ny.build_ruleset(2099, is_active=False)
        defn_v2.rules_version = "v2"

        fresh_registry.register(defn_v1)
        fresh_registry.register(defn_v2)

        # v1 is active initially
        assert fresh_registry.get_ruleset("NY", 2099).rules_version == "v1"

        # promote v2
        fresh_registry.set_active("NY", 2099, "v2")
        assert fresh_registry.get_ruleset("NY", 2099).rules_version == "v2"

    def test_list_jurisdictions(self):
        jxs = registry.list_jurisdictions()
        assert "NY" in jxs
        assert "MA" in jxs
        assert "US_FEDERAL" in jxs
        assert "UK" in jxs

    def test_ruleset_info_fields(self):
        info = registry.get_ruleset("NY", 2025).to_info()
        assert info.jurisdiction == "NY"
        assert info.tax_year == 2025
        assert info.rules_version == "v1"
        assert info.provisional is False
        assert info.counting_method == CountingMethod.ANY_PRESENCE.value


# ─────────────────────────────────────────────────────────────
# Multi-jurisdiction evaluator
# ─────────────────────────────────────────────────────────────

class TestMultiJurisdictionEvaluator:

    def test_ny_day_counts_us_not_uk(self):
        day = _day(date(2025, 4, 1), _interval(address="Manhattan, New York, NY 10001"))
        rulesets = [
            registry.get_ruleset("NY", 2025),
            registry.get_ruleset("US_FEDERAL", 2025),
            registry.get_ruleset("UK", 2025),
        ]
        result = evaluate_day_all_jurisdictions(day, rulesets)
        assert result["NY"].counted is True
        assert result["US_FEDERAL"].counted is True
        assert result["UK"].counted is False

    def test_uk_day_not_ny(self):
        day = _day(date(2025, 4, 1), _interval(name="Buckingham Palace", address="London, England, UK"))
        rulesets = [registry.get_ruleset(jx, 2025) for jx in ("NY", "UK", "US_FEDERAL")]
        result = evaluate_day_all_jurisdictions(day, rulesets)
        assert result["UK"].counted is True
        assert result["NY"].counted is False
        assert result["US_FEDERAL"].counted is False


# ─────────────────────────────────────────────────────────────
# API integration tests
# ─────────────────────────────────────────────────────────────

def _upload_and_get_import_id(client, timeline_objects: list, year: int, month: str) -> int:
    data = make_timeline_json(timeline_objects)
    zb = make_zip({slh_path(year, month): data})
    resp = client.post(
        "/imports/timeline-zip",
        files={"file": (f"{year}_{month}.zip", zb, "application/zip")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


class TestRulesAPI:

    def test_evaluate_ny_returns_result(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [make_place_visit("Empire State", "350 5th Ave, New York, NY 10118", 407580000, -739835000,
                              "2025-06-10T08:00:00", "2025-06-10T20:00:00")],
            2025, "june",
        )
        resp = api_client.post("/rules/evaluate", json={
            "import_id": import_id,
            "start_date": "2025-06-10",
            "end_date": "2025-06-10",
            "jurisdiction": "NY",
            "tax_year": 2025,
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["jurisdiction"] == "NY"
        assert body["total_days"] == 1
        assert "2025-06-10" in body["counted_dates"]

    def test_evaluate_ny_case_insensitive_jurisdiction(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [make_place_visit("Times Sq", "Times Square, New York, NY", 407580000, -739835000,
                              "2025-06-10T08:00:00", "2025-06-10T18:00:00")],
            2025, "june",
        )
        resp = api_client.post("/rules/evaluate", json={
            "import_id": import_id,
            "start_date": "2025-06-10",
            "end_date": "2025-06-10",
            "jurisdiction": "ny",   # lower-case
            "tax_year": 2025,
        })
        assert resp.status_code == 200
        assert resp.json()["total_days"] == 1

    def test_evaluate_us_federal_split_day(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [
                make_place_visit("LHR", "Heathrow, London, England, UK", 514706000, -3619000,
                                 "2025-07-01T00:00:00", "2025-07-01T10:00:00"),
                make_place_visit("JFK", "JFK Airport, Queens, New York, NY", 407444000, -738478000,
                                 "2025-07-01T15:00:00", "2025-07-01T23:59:00"),
            ],
            2025, "july",
        )
        resp = api_client.post("/rules/evaluate", json={
            "import_id": import_id,
            "start_date": "2025-07-01",
            "end_date": "2025-07-01",
            "jurisdiction": "US_FEDERAL",
            "tax_year": 2025,
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_days"] == 1
        assert body["split_days_count"] == 1

    def test_evaluate_unknown_jurisdiction_404(self, api_client):
        resp = api_client.post("/rules/evaluate", json={
            "import_id": 1,
            "start_date": "2025-01-01",
            "end_date": "2025-01-31",
            "jurisdiction": "ATLANTIS",
            "tax_year": 2025,
        })
        assert resp.status_code == 404

    def test_evaluate_end_before_start_422(self, api_client):
        resp = api_client.post("/rules/evaluate", json={
            "import_id": 1,
            "start_date": "2025-06-10",
            "end_date": "2025-06-01",
            "jurisdiction": "NY",
            "tax_year": 2025,
        })
        assert resp.status_code == 422

    def test_evaluate_monthly_breakdown_present(self, api_client):
        objects = [
            make_place_visit(f"Hotel {i}", f"Manhattan, New York, NY 1000{i}",
                             407580000, -739835000,
                             f"2025-06-{10+i:02d}T08:00:00", f"2025-06-{10+i:02d}T20:00:00")
            for i in range(3)
        ]
        import_id = _upload_and_get_import_id(api_client, objects, 2025, "june")
        resp = api_client.post("/rules/evaluate", json={
            "import_id": import_id,
            "start_date": "2025-06-01",
            "end_date": "2025-06-30",
            "jurisdiction": "NY",
            "tax_year": 2025,
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_days"] == 3
        assert len(body["monthly_breakdown"]) == 1
        mb = body["monthly_breakdown"][0]
        assert mb["year"] == 2025
        assert mb["month"] == 6
        assert mb["days_counted"] == 3

    def test_list_jurisdictions(self, api_client):
        resp = api_client.get("/rules/jurisdictions")
        assert resp.status_code == 200
        jxs = [j["jurisdiction"] for j in resp.json()]
        assert "NY" in jxs
        assert "MA" in jxs
        assert "US_FEDERAL" in jxs
        assert "UK" in jxs

    def test_get_jurisdiction_year(self, api_client):
        resp = api_client.get("/rules/jurisdictions/NY/2025")
        assert resp.status_code == 200
        body = resp.json()
        assert body["jurisdiction"] == "NY"
        assert body["tax_year"] == 2025
        assert body["rules_version"] == "v1"
        assert body["provisional"] is False

    def test_get_ma_is_provisional(self, api_client):
        resp = api_client.get("/rules/jurisdictions/MA/2025")
        assert resp.status_code == 200
        assert resp.json()["provisional"] is True

    def test_get_unknown_jurisdiction_404(self, api_client):
        resp = api_client.get("/rules/jurisdictions/ZZ/2025")
        assert resp.status_code == 404

    def test_day_evaluation_all_jurisdictions(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [make_place_visit("Hotel", "New York, NY 10001", 407580000, -739835000,
                              "2025-08-15T10:00:00", "2025-08-15T22:00:00")],
            2025, "august",
        )
        resp = api_client.get(
            "/rules/day/2025-08-15",
            params={"import_id": import_id, "tax_year": 2025},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["date"] == "2025-08-15"
        assert "intervals" in body
        assert "evaluations" in body
        # NY and US_FEDERAL should be counted; UK should not
        assert body["evaluations"]["NY"]["counted"] is True
        assert body["evaluations"]["US_FEDERAL"]["counted"] is True
        assert body["evaluations"]["UK"]["counted"] is False

    def test_day_evaluation_explanation_text(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [make_place_visit("Hotel", "New York, NY 10001", 407580000, -739835000,
                              "2025-08-15T10:00:00", "2025-08-15T22:00:00")],
            2025, "august",
        )
        resp = api_client.get(
            "/rules/day/2025-08-15",
            params={"import_id": import_id, "tax_year": 2025},
        )
        ny_eval = resp.json()["evaluations"]["NY"]
        assert "explanation" in ny_eval
        assert len(ny_eval["explanation"]) > 0

    def test_evaluate_with_rules_version_pinned(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [make_place_visit("Times Sq", "New York, NY 10036", 407580000, -739835000,
                              "2025-09-01T10:00:00", "2025-09-01T18:00:00")],
            2025, "september",
        )
        resp = api_client.post("/rules/evaluate", json={
            "import_id": import_id,
            "start_date": "2025-09-01",
            "end_date": "2025-09-01",
            "jurisdiction": "NY",
            "tax_year": 2025,
            "rules_version": "v1",
        })
        assert resp.status_code == 200
        assert resp.json()["rules_version"] == "v1"

    def test_evaluate_response_contains_all_fields(self, api_client):
        import_id = _upload_and_get_import_id(
            api_client,
            [make_place_visit("X", "New York, NY 10001", 407580000, -739835000,
                              "2025-10-01T10:00:00", "2025-10-01T18:00:00")],
            2025, "october",
        )
        resp = api_client.post("/rules/evaluate", json={
            "import_id": import_id,
            "start_date": "2025-10-01",
            "end_date": "2025-10-01",
            "jurisdiction": "NY",
            "tax_year": 2025,
        })
        body = resp.json()
        for field in ("jurisdiction", "tax_year", "rules_version", "counting_method",
                      "total_days", "split_days_count", "counted_dates",
                      "monthly_breakdown", "day_evaluations", "notes", "provisional"):
            assert field in body, f"Missing field: {field}"
