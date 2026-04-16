"""
routers/rules.py
─────────────────
Tax-rules API endpoints:

  POST /rules/evaluate
      Evaluate a date range for one jurisdiction against a versioned rule set.

  GET  /rules/jurisdictions
      List all supported jurisdictions and their available rule versions.

  GET  /rules/jurisdictions/{jurisdiction}/{tax_year}
      Details for the active rule set for a given jurisdiction/year.

  GET  /rules/day/{date}
      Evaluate a single day across ALL registered jurisdictions.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.daily_expander import get_day_summary, get_range_summary
from app.database import get_db
from app.models import TimelineObject
from app.rules.evaluator import evaluate, evaluate_day_all_jurisdictions
from app.rules.models import (
    EvaluateRequest,
    EvaluationResult,
    JurisdictionVersions,
    MultiJurisdictionDayResult,
    RuleSetInfo,
)
from app.rules.registry import registry

router = APIRouter(prefix="/rules", tags=["rules"])

_MAX_EVAL_DAYS = 366


# ─────────────────────────────────────────────────────────────
# POST /rules/evaluate
# ─────────────────────────────────────────────────────────────

@router.post(
    "/evaluate",
    response_model=EvaluationResult,
    status_code=status.HTTP_200_OK,
    summary="Evaluate a date range for one jurisdiction",
    description=(
        "Applies the specified jurisdiction's counting rules to every calendar "
        "day in the requested range.  Pass `rules_version` to pin to a specific "
        "version; omit it to use the active version."
    ),
)
def evaluate_range(
    req: EvaluateRequest,
    db: Session = Depends(get_db),
) -> EvaluationResult:
    # ── Validate range ────────────────────────────────────────
    if req.end_date < req.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'end_date' must be >= 'start_date'.",
        )
    if (req.end_date - req.start_date).days > _MAX_EVAL_DAYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Date range exceeds maximum of {_MAX_EVAL_DAYS} days.",
        )

    # ── Resolve rule set ──────────────────────────────────────
    try:
        ruleset = registry.get_ruleset(
            req.jurisdiction, req.tax_year, req.rules_version
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        )

    # ── Fetch timeline objects ────────────────────────────────
    range_start = datetime.combine(req.start_date, datetime.min.time())
    range_end   = datetime.combine(req.end_date + timedelta(days=1), datetime.min.time())

    objects = (
        db.query(TimelineObject)
        .filter(
            TimelineObject.import_id == req.import_id,
            TimelineObject.start_timestamp < range_end,
            TimelineObject.end_timestamp   > range_start,
        )
        .order_by(TimelineObject.start_timestamp)
        .all()
    )

    # ── Build daily summaries ─────────────────────────────────
    day_summaries = get_range_summary(objects, req.start_date, req.end_date)

    # ── Evaluate ──────────────────────────────────────────────
    return evaluate(day_summaries, ruleset)


# ─────────────────────────────────────────────────────────────
# GET /rules/jurisdictions
# ─────────────────────────────────────────────────────────────

@router.get(
    "/jurisdictions",
    response_model=list[JurisdictionVersions],
    summary="List all supported jurisdictions",
    description="Returns all registered jurisdictions with their available rule versions.",
)
def list_jurisdictions() -> list[JurisdictionVersions]:
    return [
        registry.get_jurisdiction_summary(jx)
        for jx in registry.list_jurisdictions()
    ]


# ─────────────────────────────────────────────────────────────
# GET /rules/jurisdictions/{jurisdiction}/{tax_year}
# ─────────────────────────────────────────────────────────────

@router.get(
    "/jurisdictions/{jurisdiction}/{tax_year}",
    response_model=RuleSetInfo,
    summary="Get the active rule set for a jurisdiction and tax year",
)
def get_jurisdiction_year(jurisdiction: str, tax_year: int) -> RuleSetInfo:
    try:
        defn = registry.get_ruleset(jurisdiction, tax_year)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return defn.to_info()


# ─────────────────────────────────────────────────────────────
# GET /rules/day/{date}
# ─────────────────────────────────────────────────────────────

@router.get(
    "/day/{target_date}",
    response_model=MultiJurisdictionDayResult,
    summary="Evaluate one day across all jurisdictions",
    description=(
        "Returns the raw location intervals for a day plus how that day "
        "evaluates under the active rule set for each registered jurisdiction. "
        "Requires import_id to scope the query."
    ),
)
def evaluate_day(
    target_date: date,
    import_id: int = Query(..., description="Import to scope the query to"),
    tax_year: int  = Query(..., description="Tax year to use for rule selection"),
    db: Session = Depends(get_db),
) -> MultiJurisdictionDayResult:
    # Fetch timeline objects for this day
    day_start = datetime.combine(target_date, datetime.min.time())
    day_end   = datetime.combine(target_date + timedelta(days=1), datetime.min.time())

    objects = (
        db.query(TimelineObject)
        .filter(
            TimelineObject.import_id == import_id,
            TimelineObject.start_timestamp < day_end,
            TimelineObject.end_timestamp   > day_start,
        )
        .order_by(TimelineObject.start_timestamp)
        .all()
    )

    day_summary = get_day_summary(objects, target_date)

    # Get the active rule set for each jurisdiction for this tax year
    rulesets = []
    for jx in registry.list_jurisdictions():
        try:
            rulesets.append(registry.get_ruleset(jx, tax_year))
        except KeyError:
            pass  # no rule for this jurisdiction/year combo — skip

    evaluations = evaluate_day_all_jurisdictions(day_summary, rulesets)

    return MultiJurisdictionDayResult(
        date=target_date,
        intervals=day_summary.intervals,
        evaluations=evaluations,
    )
