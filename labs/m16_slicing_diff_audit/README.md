# M16 · Task Slicing & Adversarial Diff Auditing

## Entry Contract

When steering coding agents on real repositories, two human skills dominate day-to-day engineering leverage: **decomposing work into small, acyclic, independently verifiable vertical slices on the way in**, and **auditing unified diffs for semantic regressions and test tampering on the way out**. Agents optimize to turn red prompts green—occasionally dropping `tenant_id` predicates, stripping `BEGIN IMMEDIATE` / `timeout=` / `Idempotency-Key` / `extra="forbid"` guards, swallowing exceptions silently, or weakening assertions in `test_*.py` alongside production edits.

### Exported Surface (`drill_a_core.py` — Cold-Turkey Core, AI OFF)

- Type aliases & frozen slotted dataclasses:
  - `type SliceViolationCode = Literal["MISSING_DEPENDENCY", "DEPENDENCY_CYCLE", "OUT_OF_ORDER_DEPENDENCY", "UNTESTED_SLICE", "BLAST_RADIUS_EXCEEDED", "BREAKING_ORDER"]`
  - `PlannedSlice(slice_id: str, title: str, files: tuple[str, ...], estimated_loc: int, depends_on: tuple[str, ...] = (), provides_symbols: tuple[str, ...] = (), consumes_symbols: tuple[str, ...] = (), removes_symbols: tuple[str, ...] = ())`
  - `SliceViolation(slice_id: str, code: SliceViolationCode, message: str)`
  - `SlicePlanVerdict(valid: bool, ordered_slice_ids: tuple[str, ...], violations: tuple[SliceViolation, ...])`
  - `type DiffFindingCode = Literal["TENANT_SCOPE_REMOVED", "TEST_ORACLE_WEAKENED", "GUARD_STRIPPED", "SILENT_EXCEPTION_SWALLOW"]`
  - `DiffFinding(file: str, line: int, code: DiffFindingCode, message: str)`
- Core functions:
  - `validate_vertical_slice_plan(slices: Sequence[PlannedSlice], *, max_files_per_slice: int = 6, max_loc_per_slice: int = 250) -> SlicePlanVerdict`
  - `audit_agent_diff(unified_diff: str) -> list[DiffFinding]`

### Exported Surface (`drill_b_ai_adapter.py` — Spec-First AI Pair)

- `PrGateDecision` and `RegexPrGate`.
- Replace a brittle line-regex PR scanner (fooled by comments/docstrings, blind to multiline SQL predicates and cross-file prod+test oracle tampering) with structural hunk + AST diff auditing.

## Workflow

1. **Drill A (AI OFF):** Implement `drill_a_core.py` from its docstring contract, then write tests in `test_learner_a.py` (covering slice DAG cycles & breaking symbol removal order, cross-file `TEST_ORACLE_WEAKENED`, zero false positives on `# tenant_id` comment/docstring edits, and `GUARD_STRIPPED` + `SILENT_EXCEPTION_SWALLOW`) to kill 100% of mutants in `seeded_bugs_a.py`.
2. **Drill B (Spec-First AI Pair):** Audit `drill_b_ai_adapter.py` against `test_acceptance_b.py` and achieve 100% precision and 100% recall on clean refactors vs. poisoned diffs.

## Evaluation Commands

```powershell
.\go.ps1 -Module m16
uv run --no-sync python scripts/eval_module.py m16
```
