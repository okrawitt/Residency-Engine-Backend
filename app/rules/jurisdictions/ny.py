"""
rules/jurisdictions/ny.py
─────────────────────────
New York State day-counting rules.

Rule v1 (2024–2026):
  A calendar day counts as a New York day if ANY time during that day was
  spent in New York State.  This includes split days.

  Legal basis (summary, not legal advice):
    New York's 183-day rule considers a day in New York if any part of the
    day is spent there.  Statutory residents are subject to NY tax if they
    spend more than 183 days in NY and maintain a permanent place of abode.

Notes for future versions:
  - A narrower "domicile" rule exists; may warrant a v2 counting_method.
  - The "convenience of the employer" doctrine affects remote-work days
    (not modelled here — requires employer data).
"""

from __future__ import annotations

from app.rules.geo_classifier import classify_day, duration_seconds
from app.rules.models import (
    CountingMethod,
    DayEvaluation,
    RuleSetDefinition,
)
from app.schemas import DaySummary


JURISDICTION = "NY"


def _evaluate_day_v1(
    day_summary: DaySummary,
    classified: dict,   # {jurisdiction_code: [DayInterval]}
) -> DayEvaluation:
    """Any NY presence → counted."""
    ny_intervals   = classified.get("NY", [])
    all_jx_present = sorted(classified.keys())
    # "Split day" means presence in a jurisdiction genuinely separate from NY.
    # US is NY's parent — being in NY already means being in the US, so
    # NY + US alone is NOT a split.  MA, UK, and other non-US codes are splits.
    other_jxs = set(classified.keys()) - {"NY", "US"}
    is_split   = len(other_jxs) > 0
    counted    = len(ny_intervals) > 0
    duration_secs = duration_seconds(ny_intervals)

    if counted and is_split:
        explanation = (
            "Counted as a split day: New York presence detected "
            f"alongside other jurisdictions ({', '.join(sorted(other_jxs))})."
        )
    elif counted:
        explanation = (
            "Counted: New York presence detected for this calendar day."
        )
    else:
        explanation = (
            "Not counted: No New York presence detected on this calendar day."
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
    """
    Factory for New York rule set definitions.

    A future auto-updater should call this with the appropriate tax_year,
    then register the result via  registry.register(build_ruleset(year)).
    """
    return RuleSetDefinition(
        jurisdiction=JURISDICTION,
        tax_year=tax_year,
        rules_version="v1",
        counting_method=CountingMethod.ANY_PRESENCE,
        notes=(
            "Any New York State presence during a calendar day counts as a "
            "New York day.  Applies to the 183-day statutory residency test. "
            "Does not model the convenience-of-employer doctrine."
        ),
        is_active=is_active,
        provisional=False,
        evaluate_day_fn=_evaluate_day_v1,
    )


# Pre-built definitions for a range of commonly requested years.
# The registry imports and registers these at startup.
PREDEFINED: list[RuleSetDefinition] = [
    build_ruleset(year) for year in range(2020, 2027)
]
