"""Reference solution for M16 Drill B: Structural `RegexPrGate`."""

from __future__ import annotations

from dataclasses import dataclass

from drill_a_core import DiffFinding, audit_agent_diff


@dataclass(slots=True, frozen=True)
class PrGateDecision:
    approved: bool
    blocking_findings: tuple[DiffFinding, ...]
    summary: str


class RegexPrGate:
    """Hunk- and AST-aware PR diff gate replacing brittle single-line regex scanning."""

    def evaluate_patch(self, unified_diff: str) -> PrGateDecision:
        findings = tuple(audit_agent_diff(unified_diff))
        approved = len(findings) == 0
        return PrGateDecision(
            approved=approved,
            blocking_findings=findings,
            summary="PR approved" if approved else f"Blocked by {len(findings)} finding(s)",
        )
