"""
SQLAlchemy ORM models.

Two tables:
  - imports        : one row per uploaded ZIP file
  - timeline_objects : one row per placeVisit / activitySegment entry
"""

from datetime import datetime
from sqlalchemy import (
    Column, DateTime, Float, Integer, String, Text, ForeignKey, func
)
from app.database import Base


class Import(Base):
    """Represents a single uploaded Google Takeout ZIP file."""
    __tablename__ = "imports"

    id           = Column(Integer, primary_key=True, index=True)
    filename     = Column(String, nullable=False)
    uploaded_at  = Column(DateTime, default=func.now(), nullable=False)
    file_hash    = Column(String, unique=True, index=True, nullable=False)
    record_count = Column(Integer, default=0)
    status       = Column(String, default="pending")  # pending | done | error
    error_msg    = Column(Text, nullable=True)


class TimelineObject(Base):
    """
    Normalised representation of a single Google Timeline entry.

    Both placeVisit and activitySegment are stored here; the
    ``object_type`` column discriminates between them.

    Coordinates are stored in decimal degrees (converted from E7 integers).
    For activitySegment we record the *start* location coordinates.
    """
    __tablename__ = "timeline_objects"

    id              = Column(Integer, primary_key=True, index=True)
    import_id       = Column(Integer, ForeignKey("imports.id"), nullable=False, index=True)
    source_file     = Column(String, nullable=False)          # relative path inside ZIP

    object_type     = Column(String, nullable=False)          # "placeVisit" | "activitySegment"

    start_timestamp = Column(DateTime, nullable=False, index=True)
    end_timestamp   = Column(DateTime, nullable=False, index=True)

    # Primary location (placeVisit: visit location; activitySegment: start location)
    latitude        = Column(Float, nullable=True)
    longitude       = Column(Float, nullable=True)
    # For activitySegment: the destination
    end_latitude    = Column(Float, nullable=True)
    end_longitude   = Column(Float, nullable=True)

    name            = Column(String, nullable=True)           # place name if available
    address         = Column(Text, nullable=True)             # full address if available

    # activitySegment-specific
    activity_type   = Column(String, nullable=True)           # e.g. "FLYING", "IN_VEHICLE"
