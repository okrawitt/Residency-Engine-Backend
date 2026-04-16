"""
test_normalization.py – unit tests for app/normalization.py
"""

from __future__ import annotations

from app.models import Import, TimelineObject
from app.normalization import (
    compute_file_hash,
    find_existing_import,
    ingest_parsed_objects,
)
from app.parser import parse_json_file
from tests.conftest import (
    make_place_visit,
    make_activity_segment,
    make_timeline_json,
)


class TestComputeFileHash:
    def test_is_hex_string(self):
        h = compute_file_hash(b"hello")
        assert isinstance(h, str)
        assert len(h) == 64  # SHA-256 hex

    def test_deterministic(self):
        assert compute_file_hash(b"abc") == compute_file_hash(b"abc")

    def test_different_bytes_different_hash(self):
        assert compute_file_hash(b"abc") != compute_file_hash(b"xyz")


class TestFindExistingImport:
    def test_returns_none_when_not_found(self, db_session):
        result = find_existing_import(db_session, "nonexistent_hash")
        assert result is None

    def test_returns_existing_import(self, db_session):
        imp = Import(filename="test.zip", file_hash="abc123", status="done")
        db_session.add(imp)
        db_session.commit()

        found = find_existing_import(db_session, "abc123")
        assert found is not None
        assert found.file_hash == "abc123"


class TestIngestParsedObjects:
    def _make_parsed(self, n: int = 2):
        data = make_timeline_json([
            make_place_visit("Place A", "Address A", 400000000, 0,
                             "2025-01-01T08:00:00", "2025-01-01T10:00:00"),
            make_activity_segment(400000000, 0, 510000000, 0,
                                  "2025-01-01T10:00:00", "2025-01-01T14:00:00"),
        ][:n])
        return parse_json_file(data)

    def test_creates_import_record(self, db_session):
        parsed = self._make_parsed()
        imp = ingest_parsed_objects(db_session, "test.zip", "hash1", parsed)

        assert imp.id is not None
        assert imp.status == "done"
        assert imp.filename == "test.zip"
        assert imp.file_hash == "hash1"

    def test_correct_record_count(self, db_session):
        parsed = self._make_parsed(2)
        imp = ingest_parsed_objects(db_session, "test.zip", "hash2", parsed)
        assert imp.record_count == 2

    def test_timeline_objects_written(self, db_session):
        parsed = self._make_parsed(2)
        imp = ingest_parsed_objects(db_session, "test.zip", "hash3", parsed)

        rows = db_session.query(TimelineObject).filter_by(import_id=imp.id).all()
        assert len(rows) == 2

    def test_place_visit_fields_stored(self, db_session):
        data = make_timeline_json([
            make_place_visit("Louvre", "Rue de Rivoli, Paris", 488606000, 23469000,
                             "2025-03-15T09:00:00", "2025-03-15T13:00:00"),
        ])
        parsed = parse_json_file(data)
        imp = ingest_parsed_objects(db_session, "test.zip", "hash4", parsed)

        row = db_session.query(TimelineObject).filter_by(import_id=imp.id).first()
        assert row.object_type == "placeVisit"
        assert row.name == "Louvre"
        assert row.address == "Rue de Rivoli, Paris"
        assert abs(row.latitude - 48.8606) < 1e-4
        assert abs(row.longitude - 2.3469) < 1e-4
        assert row.end_latitude is None

    def test_activity_segment_fields_stored(self, db_session):
        data = make_timeline_json([
            make_activity_segment(
                407128000, -740060000,
                515000000, -1250000,
                "2025-05-01T06:00:00", "2025-05-01T13:00:00",
                activity_type="FLYING",
            )
        ])
        parsed = parse_json_file(data)
        imp = ingest_parsed_objects(db_session, "test.zip", "hash5", parsed)

        row = db_session.query(TimelineObject).filter_by(import_id=imp.id).first()
        assert row.object_type == "activitySegment"
        assert row.activity_type == "FLYING"
        assert abs(row.latitude - 40.7128) < 1e-4
        assert abs(row.end_latitude - 51.5) < 1e-1

    def test_zero_objects_import_still_succeeds(self, db_session):
        imp = ingest_parsed_objects(db_session, "empty.zip", "hash6", [])
        assert imp.status == "done"
        assert imp.record_count == 0

    def test_multiple_imports_independent(self, db_session):
        parsed1 = self._make_parsed(1)
        parsed2 = self._make_parsed(2)

        imp1 = ingest_parsed_objects(db_session, "a.zip", "hash_a", parsed1)
        imp2 = ingest_parsed_objects(db_session, "b.zip", "hash_b", parsed2)

        rows1 = db_session.query(TimelineObject).filter_by(import_id=imp1.id).all()
        rows2 = db_session.query(TimelineObject).filter_by(import_id=imp2.id).all()
        assert len(rows1) == 1
        assert len(rows2) == 2
