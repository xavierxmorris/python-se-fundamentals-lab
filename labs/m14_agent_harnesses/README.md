# M14 · Agent Harnesses: `<5s` Test Slices, AST Architecture Gates & `AGENTS.md` Invariants

## Entry Contract

Coding agents are governed by feedback-loop speed and diagnostic precision. Prose guidelines in an unverified `AGENTS.md` decay quickly, regex import checks miss relative imports (`from ..infra import db`), and naive test-selection scripts treat `pytest` exit code `5` ("no tests collected") as a green pass. This module drills **stdlib `ast` architecture & async-blocking linters**, **transitive reverse-dependency `<5s` test slice selection**, and **executable `AGENTS.md` drift verification**.

### Exported Surface (`drill_a_core.py` — Cold-Turkey Core, AI OFF)

- Constants & Exceptions:
  - `DEFAULT_GLOBAL_TRIGGERS: Final[frozenset[str]]` (`{"pyproject.toml", "conftest.py", "uv.lock"}`)
  - `EmptyTestSliceError(Exception)`
- Frozen slotted dataclasses:
  - `LayerRule(rule_id: str, source_prefix: str, forbidden_prefixes: tuple[str, ...], remediation: str)`
  - `ArchViolation(file: str, line: int, rule_id: str, message: str, remediation: str)`
  - `ContractDriftError(line: int, kind: Literal["missing_path", "unverified_command"], token: str, message: str)`
- Core harness functions:
  - `check_architecture_rules(source_tree: Mapping[str, str], layer_rules: Sequence[LayerRule]) -> list[ArchViolation]`
  - `select_impacted_tests(import_graph: Mapping[str, AbstractSet[str]], changed_files: Iterable[str], all_tests: AbstractSet[str], global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS) -> tuple[str, ...]`
  - `validate_agents_md(markdown_text: str, repo_paths: AbstractSet[str], allowed_commands: AbstractSet[str]) -> list[ContractDriftError]`

### Exported Surface (`drill_b_ai_adapter.py` — Spec-First AI Pair)

- `PytestRunnerPort` (`Protocol` with `run_pytest(self, test_targets: Sequence[str]) -> int`), `GateRunReport`, and `InnerLoopGateRunner`.
- Fix `pytest` exit code `5` greenwashing, missing relative-import AST checks, 1-hop test-slice truncation, and non-deterministic ordering.

## Workflow

1. **Drill A (AI OFF):** Implement `drill_a_core.py` from its docstring contract, then write tests in `test_learner_a.py` (covering relative `ImportFrom` resolution, 2-hop transitive test impact, `EmptyTestSliceError` on 0 matches, and `conftest.py`/`pyproject.toml` full-suite escalation) to kill 100% of mutants in `seeded_bugs_a.py`.
2. **Drill B (Spec-First AI Pair):** Audit `drill_b_ai_adapter.py` against `test_acceptance_b.py` and remediate all harness blindspots.

## Evaluation Commands

```powershell
.\go.ps1 -Module m14
uv run --no-sync python scripts/eval_module.py m14
```
