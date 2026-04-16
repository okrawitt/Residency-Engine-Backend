"""
rules/jurisdictions/us_federal.py
──────────────────────────────────
US Federal (Substantial Presence Test) day-counting rules.

Rule v1:
  A calendar day counts as a US day if ANY time during that day was spent
  in the United States.

  Legal basis (summary, not legal advice):
    Under IRC § 7701(b)(3), the Substantial Presence Test (SPT) counts a
    person as a US resident if they are present in the US for at least
    31 days in the current year AND the weighted sum
      (days_this_year × 1) + (days_last_year × 1/3) + (days_two_years_ago × 1/6)
    ≥ 183.

    A "day of presence" generally includes ANY part of a calendar day spent
    in the US.  This rule implements that definition.

  Note: De minimis exceptions and treaty tiebreakers are not yet modelled.
"""

from __future__ import annotations

from app.rules.geo_classifier import duration_seconds
from app.rules.models import CountingMethod, DayEvaluation, RuleSetDefinition
from app.schemas import DaySummary


JURISDICTION = "US_FEDERAL"


def _evaluate_day_v1(
    day_summary: DaySummary,
    classified: dict,
) -> DayEvaluation:
    """Any US presence → counted."""
    us_intervals   = classified.get("US", [])
    all_jx_present = sorted(classified.keys())
    # "Split day": presence somewhere outside the United States.
    # NY and MA are US states — US + NY alone is not a split.
    # Any non-US jurisdiction (UK, etc.) makes it a split.
    _US_CHILDREN = {"NY", "MA"}  # known US-state codes in our classifier
    other_jxs   = set(classified.keys()) - {"US"} - _US_CHILDREN
    is_split     = len(other_jxs) > 0
    counted      = len(us_intervals) > 0
    duration_secs = duration_seconds(us_intervals)

    if counted and is_split:
        explanation = (
            "Counted as a split day: United States presence detected "
            f"alongside other jurisdictions "
            f"({', '.join(sorted(other_jxs))}). "
            "Under the Substantial Presence Test, any US presence counts."
        )
    elif counted:
        explanation = (
            "Counted: United States presence detected for this calendar day. "
            "Applies to the Substantial Presence Test under IRC § 7701(b)(3)."
        )
    else:
        explanation = (
            "Not counted: No United States presence detected on this calendar day."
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
            "US Substantial Presence Test: any US presence during a calendar "
            "day counts as a day of presence.  The weighted SPT calculation "
            "(current year + prior years) is not performed here — this endpoint "
            "returns raw day counts per year.  De minimis exceptions and "
            "treaty tiebreakers are not yet modelled."
        ),
        is_active=is_active,
        provisional=False,
        evaluate_day_fn=_evaluate_day_v1,
    )


PREDEFINED: list[RuleSetDefinition] = [
    build_ruleset(year) for year in range(2020, 2027)
]
