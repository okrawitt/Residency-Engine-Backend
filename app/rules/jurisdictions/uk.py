"""
rules/jurisdictions/uk.py
─────────────────────────
United Kingdom day-counting rules.

Rule v1 (provisional skeleton):
  A calendar day counts as a UK day if ANY time during that day was spent
  in the United Kingdom.

  PROVISIONAL: The UK Statutory Residence Test (SRT) is significantly more
  complex than simple day counting.  It includes:
    - Automatic UK-resident / non-resident tests
    - Tie-breaker tests based on connections (family, accommodation, work)
    - Midnight rule: a day typically counts only if present at midnight
    - Various day-count thresholds that interact with connection factors

  Rule v1 uses the conservative "any presence" approach.  A future v2 will
  implement the SRT midnight rule and connection-factor calculations.

  Mark as provisional=True.
"""

from __future__ import annotations

from app.rules.geo_classifier import duration_seconds
from app.rules.models import CountingMethod, DayEvaluation, RuleSetDefinition
from app.schemas import DaySummary


JURISDICTION = "UK"


def _evaluate_day_v1(
    day_summary: DaySummary,
    classified: dict,
) -> DayEvaluation:
    """Any UK presence → counted (provisional)."""
    uk_intervals   = classified.get("UK", [])
    all_jx_present = sorted(classified.keys())
    # "Split day": presence somewhere genuinely separate from UK.
    other_jxs    = set(classified.keys()) - {"UK"}
    is_split     = len(other_jxs) > 0
    counted      = len(uk_intervals) > 0
    duration_secs = duration_seconds(uk_intervals)

    if counted and is_split:
        explanation = (
            "PROVISIONAL — Counted as a split day: United Kingdom presence "
            "detected alongside other jurisdictions "
            f"({', '.join(sorted(other_jxs))}). "
            "The UK SRT midnight rule and connection factors are not yet modelled."
        )
    elif counted:
        explanation = (
            "PROVISIONAL — Counted: United Kingdom presence detected for this "
            "calendar day.  UK SRT midnight rule and connection factors are "
            "not yet modelled."
        )
    else:
        explanation = (
            "Not counted: No United Kingdom presence detected on this calendar day."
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
            "PROVISIONAL: Any UK presence during a calendar day is counted. "
            "The full UK Statutory Residence Test (midnight rule, connection "
            "factors, automatic tests) is not yet modelled.  Treat results "
            "as indicative only pending a full SRT implementation (v2)."
        ),
        is_active=is_active,
        provisional=True,
        evaluate_day_fn=_evaluate_day_v1,
    )


PREDEFINED: list[RuleSetDefinition] = [
    build_ruleset(year) for year in range(2020, 2027)
]
