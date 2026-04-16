"""
rules/geo_classifier.py
───────────────────────
Classifies DayInterval instances into jurisdiction-presence buckets.

Strategy (no external geocoding):
  1. Keyword scan on name + address strings (case-insensitive).
  2. Lat/lon bounding-box fallback if coords are available.

Both strategies are applied and results are unioned.

Returns
───────
classify_day(intervals) → dict[str, list[DayInterval]]
  Maps a jurisdiction code (e.g. "NY") to the list of intervals
  that were detected as being within that jurisdiction.

From this dict callers can derive:
  - which jurisdictions were present:  set(result.keys())
  - how long was spent in a jx:        sum(duration) over result["NY"]
  - whether the day is a split day:    len(result) > 1

Jurisdiction codes used internally
───────────────────────────────────
  "NY"         New York State
  "MA"         Massachusetts
  "US"         United States (any state)
  "UK"         United Kingdom

Extending
─────────
Add a new jurisdiction by:
  1. Defining its KEYWORDS list.
  2. Adding a bounding-box checker function.
  3. Inserting a detection call in _detect_jurisdictions().
  4. Registering a RuleSetDefinition in the registry.
"""

from __future__ import annotations

from app.schemas import DayInterval


# ─────────────────────────────────────────────────────────────
# Keyword lists  (all-caps; we uppercase input before matching)
# ─────────────────────────────────────────────────────────────

_NY_KEYWORDS: frozenset[str] = frozenset({
    "NEW YORK",
    ", NY ", ", NY,", " NY,", "(NY)", "NY 1", "NY 0",   # address suffix patterns
    "MANHATTAN", "BROOKLYN", "QUEENS", "BRONX", "STATEN ISLAND",
    "NEW YORK CITY", "NYC",
})

_MA_KEYWORDS: frozenset[str] = frozenset({
    "MASSACHUSETTS",
    ", MA ", ", MA,", " MA,", "(MA)", "MA 0", "MA 1",
    "BOSTON", "CAMBRIDGE", "WORCESTER", "SPRINGFIELD",
    "NEWTON", "SOMERVILLE", "QUINCY",
})

_US_KEYWORDS: frozenset[str] = frozenset({
    "UNITED STATES", "USA", "U.S.A", "U.S.",
    # All US state abbreviations as word-boundary patterns are handled below
})

# US state abbreviations — checked with surrounding punctuation/spaces in address
_US_STATE_ABBREVS: frozenset[str] = frozenset({
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA",
    "HI","ID","IL","IN","IA","KS","KY","LA","ME","MD",
    "MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ",
    "NM","NY","NC","ND","OH","OK","OR","PA","RI","SC",
    "SD","TN","TX","UT","VT","VA","WA","WV","WI","WY",
    "DC",
})

_UK_KEYWORDS: frozenset[str] = frozenset({
    "UNITED KINGDOM", "UK", "GREAT BRITAIN",
    "ENGLAND", "SCOTLAND", "WALES", "NORTHERN IRELAND",
    "LONDON", "EDINBURGH", "MANCHESTER", "BIRMINGHAM",
    "LEEDS", "GLASGOW", "LIVERPOOL", "BRISTOL",
})


# ─────────────────────────────────────────────────────────────
# Bounding boxes  (lat_min, lat_max, lon_min, lon_max)
# ─────────────────────────────────────────────────────────────
# Approximate — good enough for this use case.

_NY_BOX    = (40.47,  45.02,  -79.77,  -71.86)
_MA_BOX    = (41.23,  42.89,  -73.51,  -69.93)
_US_BOX    = (18.91,  71.40, -179.15,  -66.93)   # lower-48 + AK + HI rough outer envelope
_UK_BOX    = (49.90,  60.85,   -8.65,    1.78)


def _in_box(lat: float, lon: float, box: tuple) -> bool:
    lat_min, lat_max, lon_min, lon_max = box
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


# ─────────────────────────────────────────────────────────────
# Per-interval detection
# ─────────────────────────────────────────────────────────────

def _detect_jurisdictions(interval: DayInterval) -> set[str]:
    """Return the set of jurisdiction codes detected in a single interval."""
    codes: set[str] = set()
    text = f"{interval.name or ''} {interval.address or ''}".upper()

    # ── New York ──────────────────────────────────────────────
    if any(kw in text for kw in _NY_KEYWORDS):
        codes.add("NY")
    elif interval.latitude is not None and interval.longitude is not None:
        if _in_box(interval.latitude, interval.longitude, _NY_BOX):
            codes.add("NY")

    # ── Massachusetts ─────────────────────────────────────────
    if any(kw in text for kw in _MA_KEYWORDS):
        codes.add("MA")
    elif interval.latitude is not None and interval.longitude is not None:
        if _in_box(interval.latitude, interval.longitude, _MA_BOX):
            codes.add("MA")

    # ── United Kingdom ────────────────────────────────────────
    if any(kw in text for kw in _UK_KEYWORDS):
        codes.add("UK")
    elif interval.latitude is not None and interval.longitude is not None:
        if _in_box(interval.latitude, interval.longitude, _UK_BOX):
            codes.add("UK")

    # ── United States ─────────────────────────────────────────
    # Detected via explicit US keywords, any US state abbreviation in address,
    # or NY/MA already detected (they imply US presence), or US bounding box.
    if any(kw in text for kw in _US_KEYWORDS):
        codes.add("US")
    elif _has_us_state_abbreviation(text):
        codes.add("US")
    elif interval.latitude is not None and interval.longitude is not None:
        if _in_box(interval.latitude, interval.longitude, _US_BOX):
            codes.add("US")

    # NY and MA presence implies US presence
    if "NY" in codes or "MA" in codes:
        codes.add("US")

    return codes


def _has_us_state_abbreviation(text: str) -> bool:
    """
    Check whether the text contains a US state abbreviation in an
    address-like context (preceded/followed by comma, space, or paren).
    """
    for abbrev in _US_STATE_ABBREVS:
        # Pattern: ", TX " or ", TX," or "(TX)" or " TX 7" (zip-code start)
        patterns = (
            f", {abbrev} ",
            f", {abbrev},",
            f"({abbrev})",
            f" {abbrev} ",
        )
        if any(p in text for p in patterns):
            return True
    return False


# ─────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────

def classify_day(intervals: list[DayInterval]) -> dict[str, list[DayInterval]]:
    """
    Classify a list of DayInterval objects into jurisdiction buckets.

    Returns a dict mapping each detected jurisdiction code to the list of
    intervals that triggered that detection.  An interval may appear in
    multiple buckets if it spans multiple jurisdictions (e.g. a connecting
    flight with both a US departure address and a UK arrival address would
    be classified into both "US" and "UK" — though in practice, individual
    place-visit intervals rarely straddle two countries).

    Empty days return an empty dict.
    """
    result: dict[str, list[DayInterval]] = {}

    for interval in intervals:
        detected = _detect_jurisdictions(interval)
        for code in detected:
            result.setdefault(code, []).append(interval)

    return result


def duration_seconds(intervals: list[DayInterval]) -> int:
    """Total seconds covered by a list of DayInterval objects."""
    return sum(
        int((iv.interval_end - iv.interval_start).total_seconds())
        for iv in intervals
    )
