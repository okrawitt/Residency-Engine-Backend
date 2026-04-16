"""
Pydantic v2 schemas used for API request/response validation and serialisation.
"""

from __future__ import annotations

from datetime import datetime, date
from typing import Optional
from pydantic import BaseModel, ConfigDict


# ─────────────────────────────────────────────
# Import schemas
# ─────────────────────────────────────────────

class ImportBase(BaseModel):
    filename: str


class ImportRead(ImportBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    uploaded_at: datetime
    file_hash: str
    record_count: int
    status: str
    error_msg: Optional[str] = None


# ─────────────────────────────────────────────
# TimelineObject schemas
# ─────────────────────────────────────────────

class TimelineObjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    import_id: int
    source_file: str
    object_type: str
    start_timestamp: datetime
    end_timestamp: datetime
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    end_latitude: Optional[float] = None
    end_longitude: Optional[float] = None
    name: Optional[str] = None
    address: Optional[str] = None
    activity_type: Optional[str] = None


# ─────────────────────────────────────────────
# Daily summary schemas
# ─────────────────────────────────────────────

class DayInterval(BaseModel):
    """A single location/activity interval within one calendar day."""
    object_id: int
    object_type: str
    name: Optional[str] = None
    address: Optional[str] = None
    activity_type: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    # For activitySegment: destination coordinates (used by geo-classifier)
    end_latitude: Optional[float] = None
    end_longitude: Optional[float] = None
    # Clipped start/end: never extend beyond the calendar day boundary
    interval_start: datetime
    interval_end: datetime


class DaySummary(BaseModel):
    """All intervals that overlap with a given calendar day."""
    date: date
    intervals: list[DayInterval]


class DailyRangeResponse(BaseModel):
    start_date: date
    end_date: date
    days: list[DaySummary]


# ─────────────────────────────────────────────
# Shared pagination / error helpers
# ─────────────────────────────────────────────

class PaginatedTimelineObjects(BaseModel):
    total: int
    offset: int
    limit: int
    items: list[TimelineObjectRead]
