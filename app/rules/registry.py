"""
rules/registry.py
─────────────────
Central registry of all versioned rule-set definitions.

The registry is a module-level singleton.  At import time the known
jurisdiction modules register their PREDEFINED rule sets.

Public API
──────────
  register(definition)
      Add or replace a rule-set definition.

  get_ruleset(jurisdiction, tax_year, rules_version=None) -> RuleSetDefinition
      Retrieve a definition.  Passing rules_version=None returns the active
      version for that (jurisdiction, tax_year) pair.

  list_jurisdictions() -> list[str]
      All registered jurisdiction codes.

  list_rulesets(jurisdiction=None) -> list[RuleSetInfo]
      All rule-set metadata, optionally filtered by jurisdiction.

  set_active(jurisdiction, tax_year, rules_version)
      Mark a specific version as the active one.  Demotes all other versions
      for that (jurisdiction, tax_year) pair.

Architecture note for future auto-updater
─────────────────────────────────────────
  An automatic updater that fetches official source material should:
    1.  Build a new RuleSetDefinition (e.g. by calling
        ny.build_ruleset(year, ..., rules_version="v2")).
    2.  Call  register(new_definition)   to insert it.
    3.  Call  set_active(jurisdiction, tax_year, "v2")   to promote it.

  The registry is in-process only; a production system might persist
  rule-set metadata (minus the callable) to the database and reload on
  startup.
"""

from __future__ import annotations

from app.rules.models import JurisdictionVersions, RuleSetDefinition, RuleSetInfo


class _RuleRegistry:
    """
    Internal singleton registry.  Keys are (JURISDICTION, tax_year, version).
    """

    def __init__(self) -> None:
        # {(jurisdiction, tax_year, version): RuleSetDefinition}
        self._store: dict[tuple, RuleSetDefinition] = {}

    # ── Mutation ─────────────────────────────────────────────

    def register(self, definition: RuleSetDefinition) -> None:
        """Add or replace a rule-set definition."""
        key = (
            definition.jurisdiction.upper(),
            definition.tax_year,
            definition.rules_version,
        )
        self._store[key] = definition

    def set_active(
        self,
        jurisdiction: str,
        tax_year: int,
        rules_version: str,
    ) -> None:
        """
        Mark a specific version as active; demote all others for that
        (jurisdiction, tax_year) pair.
        """
        jx = jurisdiction.upper()
        for (j, y, v), defn in self._store.items():
            if j == jx and y == tax_year:
                # Mutate in-place (dataclass fields are mutable)
                defn.is_active = (v == rules_version)

    # ── Queries ──────────────────────────────────────────────

    def get_ruleset(
        self,
        jurisdiction: str,
        tax_year: int,
        rules_version: str | None = None,
    ) -> RuleSetDefinition:
        """
        Return the requested rule-set definition.

        If rules_version is None, return the active version.
        Raises KeyError if not found.
        """
        jx = jurisdiction.upper()

        if rules_version is not None:
            key = (jx, tax_year, rules_version)
            if key not in self._store:
                raise KeyError(
                    f"No rule set registered for {jx}/{tax_year}/{rules_version}."
                )
            return self._store[key]

        # Find the active version
        candidates = [
            defn
            for (j, y, _), defn in self._store.items()
            if j == jx and y == tax_year and defn.is_active
        ]
        if not candidates:
            raise KeyError(
                f"No active rule set registered for jurisdiction={jx}, "
                f"tax_year={tax_year}."
            )
        # If somehow multiple are active, prefer the lexicographically last version
        return sorted(candidates, key=lambda d: d.rules_version)[-1]

    def list_jurisdictions(self) -> list[str]:
        """All unique jurisdiction codes currently registered (sorted)."""
        return sorted({j for j, _, _ in self._store})

    def list_rulesets(
        self, jurisdiction: str | None = None
    ) -> list[RuleSetInfo]:
        """
        Return API-facing metadata for all registered rule sets,
        optionally filtered by jurisdiction.
        """
        results = []
        for (j, _y, _v), defn in sorted(self._store.items()):
            if jurisdiction is None or j == jurisdiction.upper():
                results.append(defn.to_info())
        return results

    def get_jurisdiction_summary(
        self, jurisdiction: str
    ) -> JurisdictionVersions:
        jx = jurisdiction.upper()
        rulesets = self.list_rulesets(jx)
        if not rulesets:
            raise KeyError(f"No rule sets registered for jurisdiction={jx}.")
        years = sorted({r.tax_year for r in rulesets})
        return JurisdictionVersions(
            jurisdiction=jx,
            available_years=years,
            rule_sets=rulesets,
        )


# ── Module-level singleton ────────────────────────────────────

registry = _RuleRegistry()


# ── Bootstrap: register all predefined rule sets ─────────────

def _bootstrap() -> None:
    from app.rules.jurisdictions import ma, ny, uk, us_federal  # noqa: PLC0415
    for module in (ny, ma, us_federal, uk):
        for defn in module.PREDEFINED:
            registry.register(defn)


_bootstrap()
