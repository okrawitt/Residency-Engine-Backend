"""
parser.py
─────────
Responsible for:
  1. Accepting a ZIP file (as bytes or a path).
  2. Locating Semantic Location History JSON files inside it.
  3. Parsing each JSON file and yielding normalised raw dicts ready for
     the normalisation module.

Nothing here touches the database; it is purely functional / side-effect free
so that it is easy to unit-test.

Google Takeout path pattern (inside the ZIP):
    Takeout/Location History (Timeline)/Semantic Location History/<year>/<YEAR_MONTH>.json
OR (older export format):
    Takeout/Location History/Semantic Location History/<year>/<YEAR_MONTH>.json

We accept both variants with a case-insensitive glob.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Any, Iterator


# ─────────────────────────────────────────────────────────────
# Data-transfer objects returned by the parser
# ─────────────────────────────────────────────────────────────

@dataclass
class ParsedTimelineObject:
    object_type: str              # "placeVisit" | "activitySegment"
    start_timestamp: datetime
    end_timestamp: datetime
    latitude: float | None        # decimal degrees
    longitude: float | None
    end_latitude: float | None    # activitySegment destination
    end_longitude: float | None
    name: str | None
    address: str | None
    activity_type: str | None
    source_file: str              # relative path inside ZIP


# ─────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────

_SEMANTIC_PATH_RE = re.compile(
    r"takeout[\\/]location history[^\\/]*[\\/]semantic location history[\\/]",
    re.IGNORECASE,
)


def _is_semantic_json(zip_path: str) -> bool:
    """Return True if the zip entry looks like a Semantic Location History JSON."""
    return bool(_SEMANTIC_PATH_RE.search(zip_path)) and zip_path.lower().endswith(".json")


def _parse_timestamp(ts: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string to a timezone-aware UTC datetime."""
    if not ts:
        return None
    # Google uses "2023-06-15T14:32:00.000Z" or "2023-06-15T14:32:00+00:00"
    ts = ts.rstrip("Z")
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)  # store as naive UTC


def _e7_to_degrees(e7: int | float | None) -> float | None:
    """Convert Google's E7 integer lat/lon to decimal degrees."""
    if e7 is None:
        return None
    return e7 / 1e7


# ─────────────────────────────────────────────────────────────
# Per-object parsers
# ─────────────────────────────────────────────────────────────

def _parse_place_visit(obj: dict[str, Any], source_file: str) -> ParsedTimelineObject | None:
    duration = obj.get("duration", {})
    start = _parse_timestamp(duration.get("startTimestamp"))
    end   = _parse_timestamp(duration.get("endTimestamp"))
    if start is None or end is None:
        return None

    location = obj.get("location", {})
    lat = _e7_to_degrees(location.get("latitudeE7"))
    lon = _e7_to_degrees(location.get("longitudeE7"))

    return ParsedTimelineObject(
        object_type="placeVisit",
        start_timestamp=start,
        end_timestamp=end,
        latitude=lat,
        longitude=lon,
        end_latitude=None,
        end_longitude=None,
        name=location.get("name"),
        address=location.get("address"),
        activity_type=None,
        source_file=source_file,
    )


def _parse_activity_segment(obj: dict[str, Any], source_file: str) -> ParsedTimelineObject | None:
    duration = obj.get("duration", {})
    start = _parse_timestamp(duration.get("startTimestamp"))
    end   = _parse_timestamp(duration.get("endTimestamp"))
    if start is None or end is None:
        return None

    start_loc = obj.get("startLocation", {})
    end_loc   = obj.get("endLocation", {})

    return ParsedTimelineObject(
        object_type="activitySegment",
        start_timestamp=start,
        end_timestamp=end,
        latitude=_e7_to_degrees(start_loc.get("latitudeE7")),
        longitude=_e7_to_degrees(start_loc.get("longitudeE7")),
        end_latitude=_e7_to_degrees(end_loc.get("latitudeE7")),
        end_longitude=_e7_to_degrees(end_loc.get("longitudeE7")),
        name=None,
        address=None,
        activity_type=obj.get("activityType"),
        source_file=source_file,
    )


# ─────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────

def parse_zip(zip_bytes: bytes) -> Iterator[ParsedTimelineObject]:
    """
    Accept raw ZIP bytes, find all Semantic Location History JSON files,
    and yield ParsedTimelineObject instances.

    Raises:
        zipfile.BadZipFile  – if the bytes are not a valid ZIP.
        ValueError          – if no semantic JSON files are found.
    """
    found_any = False

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for entry in zf.infolist():
            if not _is_semantic_json(entry.filename):
                continue
            found_any = True
            with zf.open(entry) as fh:
                import json
                try:
                    data = json.load(fh)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue  # skip malformed files, don't abort entire import

            yield from _parse_json_data(data, source_file=entry.filename)

    if not found_any:
        raise ValueError(
            "No Semantic Location History JSON files found inside the ZIP. "
            "Make sure the file is a Google Takeout export containing "
            "'Semantic Location History'."
        )


def parse_json_file(json_data: dict[str, Any], source_file: str = "unknown") -> list[ParsedTimelineObject]:
    """
    Parse a single monthly JSON dict and return a list of ParsedTimelineObjects.
    Exposed separately so tests can feed raw dicts without building a ZIP.
    """
    return list(_parse_json_data(json_data, source_file=source_file))


def _parse_json_data(data: dict[str, Any], source_file: str) -> Iterator[ParsedTimelineObject]:
    """Internal: iterate over timelineObjects in a monthly JSON dict."""
    timeline_objects = data.get("timelineObjects", [])

    for item in timeline_objects:
        if "placeVisit" in item:
            parsed = _parse_place_visit(item["placeVisit"], source_file)
        elif "activitySegment" in item:
            parsed = _parse_activity_segment(item["activitySegment"], source_file)
        else:
            continue  # unknown object type – skip

        if parsed is not None:
            yield parsed
