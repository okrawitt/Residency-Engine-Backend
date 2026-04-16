"""
routers/timeline.py
───────────────────
Endpoints:
  GET /timeline/objects                              – paginated raw records
  GET /timeline/day/{date}                           – all intervals for one day
  GET /timeline/daily-summary?start=…&end=…          – multi-day summary
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.daily_expander import get_day_summary, get_range_summary
from app.database import get_db
from app.models import TimelineObject
from app.schemas import (
    DaySummary,
    DailyRangeResponse,
    PaginatedTimelineObjects,
    TimelineObjectRead,
)

router = APIRouter(prefix="/timeline", tags=["timeline"])

_MAX_RANGE_DAYS = 366  # sanity cap for daily-summary range queries


# ─────────────────────────────────────────────────────────────
# GET /timeline/objects
# ─────────────────────────────────────────────────────────────

@router.get(
    "/objects",
    response_model=PaginatedTimelineObjects,
    summary="List raw timeline objects",
    description="Returns all stored timeline objects, optionally filtered by import_id.",
)
def list_timeline_objects(
    import_id: int | None = Query(default=None, description="Filter by import ID"),
    object_type: str | None = Query(default=None, description="Filter: 'placeVisit' or 'activitySegment'"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> PaginatedTimelineObjects:
    q = db.query(TimelineObject)
    if import_id is not None:
        q = q.filter(TimelineObject.import_id == import_id)
    if object_type is not None:
        q = q.filter(TimelineObject.object_type == object_type)

    total = q.count()
    rows = (
        q.order_by(TimelineObject.start_timestamp)
        .offset(offset)
        .limit(limit)
        .all()
    )

    return PaginatedTimelineObjects(
        total=total,
        offset=offset,
        limit=limit,
        items=[TimelineObjectRead.model_validate(r) for r in rows],
    )


# ─────────────────────────────────────────────────────────────
# GET /timeline/day/{date}
# ─────────────────────────────────────────────────────────────

@router.get(
    "/day/{target_date}",
    response_model=DaySummary,
    summary="Get all location intervals for a single day",
    description=(
        "Returns every timeline interval that overlaps with the given calendar day. "
        "Objects spanning midnight are clipped to that day's boundaries."
    ),
)
def get_day(
    target_date: date,
    db: Session = Depends(get_db),
) -> DaySummary:
    # Fetch only objects that overlap with this day
    day_start = datetime.combine(target_date, datetime.min.time())
    day_end   = datetime.combine(target_date + timedelta(days=1), datetime.min.time())

    objects = (
        db.query(TimelineObject)
        .filter(
            TimelineObject.start_timestamp < day_end,
            TimelineObject.end_timestamp   > day_start,
        )
        .order_by(TimelineObject.start_timestamp)
        .all()
    )

    return get_day_summary(objects, target_date)


# ─────────────────────────────────────────────────────────────
# GET /timeline/daily-summary
# ─────────────────────────────────────────────────────────────

@router.get(
    "/daily-summary",
    response_model=DailyRangeResponse,
    summary="Get daily summaries across a date range",
    description=(
        "Returns a DaySummary for every calendar day in [start, end] (inclusive). "
        f"Maximum range is {_MAX_RANGE_DAYS} days. "
        "Days with no data return an empty intervals list."
    ),
)
def get_daily_summary(
    start: date = Query(..., description="Start date (inclusive), YYYY-MM-DD"),
    end: date   = Query(..., description="End date (inclusive), YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> DailyRangeResponse:
    if end < start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'end' must be >= 'start'.",
        )
    if (end - start).days > _MAX_RANGE_DAYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Date range exceeds maximum of {_MAX_RANGE_DAYS} days.",
        )

    range_start = datetime.combine(start, datetime.min.time())
    range_end   = datetime.combine(end + timedelta(days=1), datetime.min.time())

    objects = (
        db.query(TimelineObject)
        .filter(
            TimelineObject.start_timestamp < range_end,
            TimelineObject.end_timestamp   > range_start,
        )
        .order_by(TimelineObject.start_timestamp)
        .all()
    )

    days = get_range_summary(objects, start, end)

    return DailyRangeResponse(start_date=start, end_date=end, days=days)
