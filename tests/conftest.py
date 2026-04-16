"""
conftest.py – shared pytest fixtures for residency-engine-backend tests.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


# ─────────────────────────────────────────────────────────────
# In-memory SQLite DB fixture (per test function)
# ─────────────────────────────────────────────────────────────

@pytest.fixture()
def db_session():
    """Yield a fresh in-memory SQLite session for each test."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def api_client(db_session):
    """
    TestClient with the DB dependency overridden to use the in-memory session.
    """
    def override_get_db():
        try:
            yield db_session
        finally:
            pass  # session lifecycle managed by db_session fixture

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


# ─────────────────────────────────────────────────────────────
# Factory helpers for building synthetic Google Timeline JSON
# ─────────────────────────────────────────────────────────────

def ts(dt_str: str) -> str:
    """Return a UTC ISO-8601 timestamp string like Google uses."""
    return dt_str + ".000Z"


def make_place_visit(
    name: str,
    address: str,
    lat_e7: int,
    lon_e7: int,
    start: str,
    end: str,
) -> dict[str, Any]:
    return {
        "placeVisit": {
            "location": {
                "latitudeE7": lat_e7,
                "longitudeE7": lon_e7,
                "name": name,
                "address": address,
            },
            "duration": {
                "startTimestamp": ts(start),
                "endTimestamp": ts(end),
            },
        }
    }


def make_activity_segment(
    start_lat_e7: int,
    start_lon_e7: int,
    end_lat_e7: int,
    end_lon_e7: int,
    start: str,
    end: str,
    activity_type: str = "FLYING",
) -> dict[str, Any]:
    return {
        "activitySegment": {
            "startLocation": {
                "latitudeE7": start_lat_e7,
                "longitudeE7": start_lon_e7,
            },
            "endLocation": {
                "latitudeE7": end_lat_e7,
                "longitudeE7": end_lon_e7,
            },
            "duration": {
                "startTimestamp": ts(start),
                "endTimestamp": ts(end),
            },
            "activityType": activity_type,
        }
    }


def make_timeline_json(timeline_objects: list[dict]) -> dict[str, Any]:
    return {"timelineObjects": timeline_objects}


def make_zip(files: dict[str, dict]) -> bytes:
    """
    Build an in-memory ZIP containing semantic location history files.

    ``files`` maps relative paths (inside the ZIP) → JSON-serialisable dicts.
    The path is assumed to be the full zip-entry name, e.g.:
        "Takeout/Location History/Semantic Location History/2025/2025_JANUARY.json"
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, data in files.items():
            zf.writestr(path, json.dumps(data))
    return buf.getvalue()


# Convenience path builder
def slh_path(year: int, month: str) -> str:
    return (
        f"Takeout/Location History/Semantic Location History"
        f"/{year}/{year}_{month.upper()}.json"
    )
