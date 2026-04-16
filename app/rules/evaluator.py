"""
rules/evaluator.py
──────────────────
Evaluates a list of DaySummary objects against a single RuleSetDefinition
and produces an EvaluationResult.

This module is the only place that bridges the daily-summary layer and the
rules layer.  It does NOT touch the database or the parser.

Public API
──────────
  evaluate(day_summaries, ruleset) -> EvaluationResult
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from app.rules.geo_classifier import classify_day
from app.rules.models import (
    DayEvaluation,
    EvaluationResult,
    MonthlyBreakdown,
    RuleSetDefinition,
)
from app.schemas import DaySummary


def evaluate(
    day_summaries: list[DaySummary],
    ruleset: RuleSetDefinition,
) -> EvaluationResult:
    """
    Apply a rule set to a sequence of DaySummary objects.

    Parameters
    ──────────
    day_summaries : list[DaySummary]
        One entry per calendar day (can include days with no intervals).
    ruleset : RuleSetDefinition
        The versioned rule set to apply.

    Returns
    ───────
    EvaluationResult
        Complete result including per-day evaluations, totals, and breakdowns.
    """
    if not day_summaries:
        return _empty_result(ruleset)

    start_date = min(ds.date for ds in day_summaries)
    end_date   = max(ds.date for ds in day_summaries)

    day_evaluations: list[DayEvaluation] = []
    counted_dates: list[date] = []
    split_days_count = 0
    monthly_map: dict[tuple[int, int], list[date]] = defaultdict(list)

    for ds in sorted(day_summaries, key=lambda d: d.date):
        # Classify all intervals for this day
        classified = classify_day(ds.intervals)

        # Apply jurisdiction-specific rule
        day_eval = ruleset.evaluate_day_fn(ds, classified)
        day_evaluations.append(day_eval)

        if day_eval.counted:
            counted_dates.append(ds.date)
            monthly_map[(ds.date.year, ds.date.month)].append(ds.date)

        if day_eval.is_split_day and day_eval.counted:
            split_days_count += 1

    # Build monthly breakdown
    monthly_breakdown = [
        MonthlyBreakdown(
            year=year,
            month=month,
            days_counted=len(dates),
            dates=sorted(dates),
        )
        for (year, month), dates in sorted(monthly_map.items())
    ]

    return EvaluationResult(
        jurisdiction=ruleset.jurisdiction,
        tax_year=ruleset.tax_year,
        rules_version=ruleset.rules_version,
        counting_method=ruleset.counting_method.value,
        notes=ruleset.notes,
        provisional=ruleset.provisional,
        start_date=start_date,
        end_date=end_date,
        total_days=len(counted_dates),
        split_days_count=split_days_count,
        counted_dates=counted_dates,
        monthly_breakdown=monthly_breakdown,
        day_evaluations=day_evaluations,
    )


def evaluate_day_all_jurisdictions(
    day_summary: DaySummary,
    rulesets: list[RuleSetDefinition],
) -> dict[str, DayEvaluation]:
    """
    Evaluate a single day against multiple rule sets simultaneously.

    Returns a dict mapping each jurisdiction code to its DayEvaluation.
    The geo-classification is performed once and shared across all rule sets.
    """
    classified = classify_day(day_summary.intervals)
    return {
        rs.jurisdiction: rs.evaluate_day_fn(day_summary, classified)
        for rs in rulesets
    }


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def _empty_result(ruleset: RuleSetDefinition) -> EvaluationResult:
    today = date.today()
    return EvaluationResult(
        jurisdiction=ruleset.jurisdiction,
        tax_year=ruleset.tax_year,
        rules_version=ruleset.rules_version,
        counting_method=ruleset.counting_method.value,
        notes=ruleset.notes,
        provisional=ruleset.provisional,
        start_date=today,
        end_date=today,
        total_days=0,
        split_days_count=0,
        counted_dates=[],
        monthly_breakdown=[],
        day_evaluations=[],
    )
