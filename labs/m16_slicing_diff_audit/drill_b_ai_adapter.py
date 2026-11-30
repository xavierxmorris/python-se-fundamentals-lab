"""M16 Drill B (Spec-First AI Pair): RegexPrGate.

WARNING: This AI-generated PR diff gate contains 3 classic failure modes:
  1. Scans raw `-` lines with regexes without stripping `#` comments or docstrings,
     blocking clean documentation/comment PRs with false positives.
  2. Compares only adjacent single lines instead of full hunk executable blocks, missing
     multiline removed `tenant_id` predicates and `timeout=None` downgrades.
  3. Completely misses cross-file `TEST_ORACLE_WEAKENED` (prod edit + weakened/deleted
     assertions in `test_*.py`) and `SILENT_EXCEPTION_SWALLOW`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from drill_a_core import DiffFinding


@dataclass(slots=True, frozen=True)
class PrGateDecision:
    approved: bool
    blocking_findings: tuple[DiffFinding, ...]
    summary: str


class RegexPrGate:
    """Flawed line-regex PR diff scanner."""

    def evaluate_patch(self, unified_diff: str) -> PrGateDecision:
        findings: list[DiffFinding] = []
        current_file = "unknown.py"
        lines = unified_diff.splitlines()

        for idx, line in enumerate(lines):
            if line.startswith("+++ b/"):
                current_file = line[6:].strip()
                continue
            if line.startswith("-") and not line.startswith("---"):
                next_line = lines[idx + 1] if idx + 1 < len(lines) else ""
                if re.search(r"tenant_id", line) and not (
                    next_line.startswith("+") and "tenant_id" in next_line
                ):
                    findings.append(
                        DiffFinding(
                            file=current_file,
                            line=1,
                            code="TENANT_SCOPE_REMOVED",
                            message="Regex detected removed tenant_id token",
                        )
                    )

        approved = len(findings) == 0
        return PrGateDecision(
            approved=approved,
            blocking_findings=tuple(findings),
            summary="PR approved" if approved else f"Blocked by {len(findings)} finding(s)",
        )
