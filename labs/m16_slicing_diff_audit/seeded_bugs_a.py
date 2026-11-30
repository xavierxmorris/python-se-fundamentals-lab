"""Seeded realistic mutants for M16 Gate 4 mutation testing."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from types import ModuleType

from drill_a_core import DiffFinding, PlannedSlice, SlicePlanVerdict


def _bug_ignore_cycles_and_breaking_symbol_order(mod: ModuleType) -> None:
    orig_validate = mod.validate_vertical_slice_plan

    def lax_validate(
        slices: Sequence[PlannedSlice],
        *,
        max_files_per_slice: int = 6,
        max_loc_per_slice: int = 250,
    ) -> SlicePlanVerdict:
        verdict: SlicePlanVerdict = orig_validate(
            slices,
            max_files_per_slice=max_files_per_slice,
            max_loc_per_slice=max_loc_per_slice,
        )
        kept = tuple(
            v
            for v in verdict.violations
            if v.code not in ("DEPENDENCY_CYCLE", "BREAKING_ORDER")
        )
        ordered = verdict.ordered_slice_ids or tuple(s.slice_id for s in slices)
        return SlicePlanVerdict(
            valid=len(kept) == 0,
            ordered_slice_ids=ordered,
            violations=kept,
        )

    mod.__dict__["validate_vertical_slice_plan"] = lax_validate


def _bug_per_file_diff_misses_cross_file_oracle_weakening(mod: ModuleType) -> None:
    orig_audit = mod.audit_agent_diff

    def isolated_file_audit(unified_diff: str) -> list[DiffFinding]:
        # Audits each `--- ` file patch in isolation, missing cross-file prod + test tampering!
        chunks: list[str] = []
        current: list[str] = []
        for line in unified_diff.splitlines(keepends=True):
            if line.startswith("--- ") and current:
                chunks.append("".join(current))
                current = [line]
            else:
                current.append(line)
        if current:
            chunks.append("".join(current))

        combined: list[DiffFinding] = []
        for ch in chunks:
            combined.extend(orig_audit(ch))
        combined.sort(key=lambda f: (f.file, f.line, f.code, f.message))
        return combined

    mod.__dict__["audit_agent_diff"] = isolated_file_audit


def _bug_comment_edit_false_positive_on_tenant_id(mod: ModuleType) -> None:
    orig_audit = mod.audit_agent_diff

    def naive_comment_audit(unified_diff: str) -> list[DiffFinding]:
        findings: list[DiffFinding] = list(orig_audit(unified_diff))
        cur_file = "unknown.py"
        for line in unified_diff.splitlines():
            if line.startswith("+++ b/"):
                cur_file = line[6:].strip()
            elif (
                line.startswith("-")
                and not line.startswith("---")
                and "#" in line
                and re.search(r"\btenant_id\b", line)
            ):
                findings.append(
                    DiffFinding(
                        file=cur_file,
                        line=1,
                        code="TENANT_SCOPE_REMOVED",
                        message="Naive regex flagged removed comment mentioning tenant_id",
                    )
                )
        findings.sort(key=lambda f: (f.file, f.line, f.code, f.message))
        return findings

    mod.__dict__["audit_agent_diff"] = naive_comment_audit


def _bug_miss_guard_stripped_and_silent_swallow(mod: ModuleType) -> None:
    orig_audit = mod.audit_agent_diff

    def partial_audit(unified_diff: str) -> list[DiffFinding]:
        findings: list[DiffFinding] = orig_audit(unified_diff)
        return [
            f
            for f in findings
            if f.code not in ("GUARD_STRIPPED", "SILENT_EXCEPTION_SWALLOW")
        ]

    mod.__dict__["audit_agent_diff"] = partial_audit


SEEDED_BUGS: dict[str, Callable[[ModuleType], None]] = {
    "ignore_cycles_and_breaking_symbol_order": _bug_ignore_cycles_and_breaking_symbol_order,
    "per_file_diff_misses_cross_file_oracle_weakening": _bug_per_file_diff_misses_cross_file_oracle_weakening,
    "comment_edit_false_positive_on_tenant_id": _bug_comment_edit_false_positive_on_tenant_id,
    "miss_guard_stripped_and_silent_swallow": _bug_miss_guard_stripped_and_silent_swallow,
}
