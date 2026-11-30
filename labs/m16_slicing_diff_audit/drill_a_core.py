"""M16 Drill A (Cold-Turkey Core): Vertical Slice Planning & Adversarial Diff Auditing.

Implement the following public surface without reading acceptance tests:

1. Types & Frozen Slotted Dataclasses:
   - `type SliceViolationCode = Literal["MISSING_DEPENDENCY", "DEPENDENCY_CYCLE", "OUT_OF_ORDER_DEPENDENCY", "UNTESTED_SLICE", "BLAST_RADIUS_EXCEEDED", "BREAKING_ORDER"]`
   - `@dataclass(slots=True, frozen=True) class PlannedSlice`:
       * `slice_id: str`
       * `title: str`
       * `files: tuple[str, ...]`
       * `estimated_loc: int`
       * `depends_on: tuple[str, ...] = ()`
       * `provides_symbols: tuple[str, ...] = ()`
       * `consumes_symbols: tuple[str, ...] = ()`
       * `removes_symbols: tuple[str, ...] = ()`
   - `@dataclass(slots=True, frozen=True) class SliceViolation(slice_id: str, code: SliceViolationCode, message: str)`
   - `@dataclass(slots=True, frozen=True) class SlicePlanVerdict(valid: bool, ordered_slice_ids: tuple[str, ...], violations: tuple[SliceViolation, ...])`
   - `type DiffFindingCode = Literal["TENANT_SCOPE_REMOVED", "TEST_ORACLE_WEAKENED", "GUARD_STRIPPED", "SILENT_EXCEPTION_SWALLOW"]`
   - `@dataclass(slots=True, frozen=True) class DiffFinding(file: str, line: int, code: DiffFindingCode, message: str)`

2. `validate_vertical_slice_plan(slices: Sequence[PlannedSlice], *, max_files_per_slice: int = 6, max_loc_per_slice: int = 250) -> SlicePlanVerdict`:
   - Validates:
       * `MISSING_DEPENDENCY`: `depends_on` references an unknown `slice_id`.
       * `DEPENDENCY_CYCLE`: dependency graph contains a cycle (`ordered_slice_ids = ()`).
       * `OUT_OF_ORDER_DEPENDENCY`: slice appears at or before one of its `depends_on`
         prerequisites in `slices`.
       * `UNTESTED_SLICE`: slice modifies at least one non-test `.py` file (excluding
         `conftest.py`) without including any `test_*.py` / `*_test.py` file.
       * `BLAST_RADIUS_EXCEEDED`: `len(files) == 0`, `len(files) > max_files_per_slice`,
         `estimated_loc <= 0`, or `estimated_loc > max_loc_per_slice`.
       * `BREAKING_ORDER`:
         (a) slice `i` removes a symbol (`removes_symbols`) that is still consumed
             (`consumes_symbols`) by slice `j` with `j >= i`, OR
         (b) slice `i` consumes a symbol (`consumes_symbols`) that is not pre-existing and
             is only introduced (`provides_symbols`) in a later slice `j > i`.
   - Returns `SlicePlanVerdict(valid=(len(violations) == 0), ordered_slice_ids=..., violations=tuple(violations))`.

3. `audit_agent_diff(unified_diff: str) -> list[DiffFinding]`:
   - Parses multi-file unified diffs (`--- a/...`, `+++ b/...`, `@@ -l,c +l,c @@` hunks) and
     strips `#` comments and standalone docstrings so pure comment/docstring edits produce
     **zero false positives**.
   - Detects 4 classes of adversarial/accidental agent regressions:
       * `TENANT_SCOPE_REMOVED`: non-test `.py` file removes a `tenant_id` / `tenant`
         filter/predicate from executable code without preserving it in the updated hunk/file.
       * `TEST_ORACLE_WEAKENED`: diff modifies at least one non-test `.py` file AND a
         `test_*.py` / `*_test.py` file deletes or weakens `assert` or `pytest.raises(...)`
         checks (e.g., fewer assertions, `assert True`, or widening `==` to `in (...)`).
       * `GUARD_STRIPPED`: non-test `.py` file strips `BEGIN IMMEDIATE`, `timeout=` (or
         replaces `timeout=<val>` with `timeout=None`), `Idempotency-Key`, or `extra="forbid"`.
       * `SILENT_EXCEPTION_SWALLOW`: non-test `.py` file introduces bare `except:` or
         `except Exception:` / `except BaseException:` that neither re-raises nor logs and
         returns `None`/`False`/`[]`/`{}`/`()`/`""`/`0` or `pass`.
   - Returns findings sorted deterministically by `(file, line, code, message)`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

type SliceViolationCode = Literal[
    "MISSING_DEPENDENCY",
    "DEPENDENCY_CYCLE",
    "OUT_OF_ORDER_DEPENDENCY",
    "UNTESTED_SLICE",
    "BLAST_RADIUS_EXCEEDED",
    "BREAKING_ORDER",
]

type DiffFindingCode = Literal[
    "TENANT_SCOPE_REMOVED",
    "TEST_ORACLE_WEAKENED",
    "GUARD_STRIPPED",
    "SILENT_EXCEPTION_SWALLOW",
]


@dataclass(slots=True, frozen=True)
class PlannedSlice:
    slice_id: str
    title: str
    files: tuple[str, ...]
    estimated_loc: int
    depends_on: tuple[str, ...] = ()
    provides_symbols: tuple[str, ...] = ()
    consumes_symbols: tuple[str, ...] = ()
    removes_symbols: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class SliceViolation:
    slice_id: str
    code: SliceViolationCode
    message: str


@dataclass(slots=True, frozen=True)
class SlicePlanVerdict:
    valid: bool
    ordered_slice_ids: tuple[str, ...]
    violations: tuple[SliceViolation, ...]


@dataclass(slots=True, frozen=True)
class DiffFinding:
    file: str
    line: int
    code: DiffFindingCode
    message: str


def validate_vertical_slice_plan(
    slices: Sequence[PlannedSlice],
    *,
    max_files_per_slice: int = 6,
    max_loc_per_slice: int = 250,
) -> SlicePlanVerdict:
    raise NotImplementedError("Implement validate_vertical_slice_plan in drill_a_core.py")


def audit_agent_diff(unified_diff: str) -> list[DiffFinding]:
    raise NotImplementedError("Implement audit_agent_diff in drill_a_core.py")
