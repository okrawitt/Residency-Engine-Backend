"""
rules/jurisdictions/ma.py
─────────────────────────
Massachusetts day-counting rules.

Rule v1 (provisional):
  Counts a calendar day if ANY time during that day was spent in
  Massachusetts.

  PROVISIONAL: The exact Massachusetts day-count rule (183-day test for
  non-residents; domicile test for residents) has additional nuance that
  is not yet modelled.  This v1 rule is a conservative placeholder that
  errs on the side of counting any MA presence.

  Mark as provisional=True so the API surfaces this caveat.
"""

from __future__ import annotations

from app.rules.geo_classifier import duration_seconds
from app.rules.models import CountingMethod, DayEvaluation, RuleSetDefinition
from app.schemas import DaySummary


JURISDICTION = "MA"


def _evaluate_day_v1(
    day_summary: DaySummary,
    classified: dict,
) -> DayEvaluation:
    """Any MA presence → counted (provisional)."""
    ma_intervals   = classified.get("MA", [])
    all_jx_present = sorted(classified.keys())
    # "Split day": presence somewhere genuinely separate from MA.
    # US is MA's parent — MA + US alone is not a split.
    other_jxs    = set(classified.keys()) - {"MA", "US"}
    is_split     = len(other_jxs) > 0
    counted      = len(ma_intervals) > 0
    duration_secs = duration_seconds(ma_intervals)

    if counted and is_split:
        explanation = (
            "PROVISIONAL — Counted as a split day: Massachusetts presence "
            "detected alongside other jurisdictions "
            f"({', '.join(sorted(other_jxs))}). "
            "Rule v1 is a conservative placeholder; full MA domicile and "
            "non-resident rules are not yet modelled."
        )
    elif counted:
        explanation = (
            "PROVISIONAL — Counted: Massachusetts presence detected for this "
            "calendar day. Rule v1 is a conservative placeholder."
        )
    else:
        explanation = (
            "Not counted: No Massachusetts presence detected on this calendar day."
        )

    return DayEvaluation(
        date=day_summary.date,
        counted=counted,
        is_split_day=is_split,
        jurisdictions_present=all_jx_present,
        duration_in_jurisdiction_seconds=duration_secs,
        explanation=explanation,
    )


def build_ruleset(tax_year: int, *, is_active: bool = True) -> RuleSetDefinition:
    return RuleSetDefinition(
        jurisdiction=JURISDICTION,
        tax_year=tax_year,
        rules_version="v1",
        counting_method=CountingMethod.ANY_PRESENCE,
        notes=(
            "PROVISIONAL: Any Massachusetts presence during a calendar day "
            "counts. Full domicile / non-resident rules are not yet modelled. "
            "Treat results as indicative only."
        ),
        is_active=is_active,
        provisional=True,
        evaluate_day_fn=_evaluate_day_v1,
    )


PREDEFINED: list[RuleSetDefinition] = [
    build_ruleset(year) for year in range(2020, 2027)
]
