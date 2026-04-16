"""
rules/models.py
───────────────
Pydantic models and internal dataclasses for the tax-rules layer.

Two categories of types live here:

  API-facing models (Pydantic BaseModel):
    - RuleSetInfo          : metadata about a rule set, returned by the API
    - DayEvaluation        : how a single day evaluated against one jurisdiction
    - EvaluationResult     : full result for a date-range evaluation
    - MonthlyBreakdown     : per-month counts within an evaluation
    - JurisdictionSummary  : list of available jurisdictions + versions
    - MultiJurisdictionDay : a day evaluated across all known jurisdictions
    - EvaluateRequest      : request body for POST /rules/evaluate

  Internal dataclass:
    - RuleSetDefinition    : holds the rule metadata + evaluation callable.
                             Never serialised directly; the registry holds these.
                             A future auto-updater inserts new RuleSetDefinitions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Callable, Optional

from pydantic import BaseModel

from app.schemas import DayInterval, DaySummary


# ─────────────────────────────────────────────────────────────
# Enumerations
# ─────────────────────────────────────────────────────────────

class CountingMethod(str, Enum):
    ANY_PRESENCE    = "any_presence"      # count if any time was spent in jurisdiction
    MAJORITY        = "majority"          # reserved: >50 % of day in jurisdiction
    OVERNIGHT       = "overnight"         # reserved: present at end-of-day midnight
    CUSTOM          = "custom"            # jurisdiction-specific logic


# ─────────────────────────────────────────────────────────────
# API-facing Pydantic models
# ─────────────────────────────────────────────────────────────

class RuleSetInfo(BaseModel):
    """Metadata about one versioned rule set (returned by the API)."""
    jurisdiction: str
    tax_year: int
    rules_version: str
    counting_method: str
    is_active: bool
    notes: str
    provisional: bool = False   # True → rule is a placeholder, not official


class DayEvaluation(BaseModel):
    """How a single calendar day evaluated against one jurisdiction."""
    date: date
    counted: bool
    is_split_day: bool                    # True when multiple jurisdictions were present
    jurisdictions_present: list[str]      # all jurisdiction codes detected this day
    duration_in_jurisdiction_seconds: int # seconds spent in the target jurisdiction
    explanation: str                      # human-readable reason for counted/not counted


class MonthlyBreakdown(BaseModel):
    """Day-count summary for one calendar month within an evaluation."""
    year: int
    month: int
    days_counted: int
    dates: list[date]


class EvaluationResult(BaseModel):
    """Full result of evaluating a date range against one rule set."""
    jurisdiction: str
    tax_year: int
    rules_version: str
    counting_method: str
    notes: str
    provisional: bool
    start_date: date
    end_date: date
    total_days: int
    split_days_count: int
    counted_dates: list[date]
    monthly_breakdown: list[MonthlyBreakdown]
    day_evaluations: list[DayEvaluation]


class JurisdictionVersions(BaseModel):
    """Available rule sets for one jurisdiction."""
    jurisdiction: str
    available_years: list[int]
    rule_sets: list[RuleSetInfo]   # all versions for all years


class MultiJurisdictionDayResult(BaseModel):
    """A single day evaluated across every registered jurisdiction."""
    date: date
    intervals: list[DayInterval]
    evaluations: dict[str, DayEvaluation]   # jurisdiction_code -> DayEvaluation


# ─────────────────────────────────────────────────────────────
# Request schema
# ─────────────────────────────────────────────────────────────

class EvaluateRequest(BaseModel):
    """Request body for POST /rules/evaluate."""
    import_id: int
    start_date: date
    end_date: date
    jurisdiction: str
    tax_year: int
    rules_version: Optional[str] = None    # omit → use active version


# ─────────────────────────────────────────────────────────────
# Internal rule-set definition (NOT serialised)
# ─────────────────────────────────────────────────────────────

# Type alias for the per-day evaluation callable.
# Signature:
#   day_summary      – the DaySummary for that date
#   classified       – geo_classifier output: {jurisdiction_code: [DayInterval, ...]}
# Returns DayEvaluation for this rule set's jurisdiction.
DayEvaluatorFn = Callable[
    ["DaySummary", "dict[str, list[DayInterval]]"],
    "DayEvaluation"
]


@dataclass
class RuleSetDefinition:
    """
    Internal holder for one versioned rule set.

    The registry stores these keyed by (jurisdiction, tax_year, rules_version).

    Architecture note
    ─────────────────
    A future auto-updater that fetches official source material should:
      1. Create a new RuleSetDefinition (or mutate an existing one's is_active flag).
      2. Call  registry.register(definition)  to add / update it.
      3. Call  registry.set_active(jurisdiction, tax_year, version)  to promote it.

    The evaluate_day_fn field is the only part that contains executable logic;
    all other fields are plain data and safe to serialise / store if needed.
    """
    jurisdiction:   str
    tax_year:       int
    rules_version:  str
    counting_method: CountingMethod
    notes:          str
    is_active:      bool
    provisional:    bool
    evaluate_day_fn: DayEvaluatorFn

    def to_info(self) -> RuleSetInfo:
        return RuleSetInfo(
            jurisdiction=self.jurisdiction,
            tax_year=self.tax_year,
            rules_version=self.rules_version,
            counting_method=self.counting_method.value,
            is_active=self.is_active,
            notes=self.notes,
            provisional=self.provisional,
        )
