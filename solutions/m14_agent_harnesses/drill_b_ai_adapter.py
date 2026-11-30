"""Reference solution for M14 Drill B: Hardened `InnerLoopGateRunner`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from drill_a_core import (
    ArchViolation,
    EmptyTestSliceError,
    LayerRule,
    check_architecture_rules,
    select_impacted_tests,
)


@runtime_checkable
class PytestRunnerPort(Protocol):
    """Executes `pytest` against an explicit sequence of test file targets."""

    def run_pytest(self, test_targets: Sequence[str]) -> int: ...


@dataclass(slots=True, frozen=True)
class GateRunReport:
    passed: bool
    arch_violations: tuple[ArchViolation, ...]
    selected_tests: tuple[str, ...]
    pytest_exit_code: int
    summary: str


class InnerLoopGateRunner:
    """Fast inner-loop gate combining AST architecture lint and targeted pytest execution."""

    def __init__(
        self,
        *,
        layer_rules: Sequence[LayerRule],
        pytest_runner: PytestRunnerPort,
    ) -> None:
        self._layer_rules = tuple(layer_rules)
        self._pytest_runner = pytest_runner

    def run(
        self,
        *,
        source_tree: Mapping[str, str],
        import_graph: Mapping[str, AbstractSet[str]],
        changed_files: Sequence[str],
        all_tests: AbstractSet[str],
    ) -> GateRunReport:
        violations = check_architecture_rules(source_tree, self._layer_rules)
        if violations:
            return GateRunReport(
                passed=False,
                arch_violations=tuple(violations),
                selected_tests=(),
                pytest_exit_code=-1,
                summary=f"{len(violations)} architecture violation(s)",
            )

        try:
            selected = select_impacted_tests(import_graph, changed_files, all_tests)
        except EmptyTestSliceError as exc:
            return GateRunReport(
                passed=False,
                arch_violations=(),
                selected_tests=(),
                pytest_exit_code=5,
                summary=str(exc),
            )

        exit_code = self._pytest_runner.run_pytest(selected)
        if exit_code == 5:
            return GateRunReport(
                passed=False,
                arch_violations=(),
                selected_tests=selected,
                pytest_exit_code=5,
                summary="pytest collected 0 tests (exit code 5)",
            )

        passed = exit_code == 0
        return GateRunReport(
            passed=passed,
            arch_violations=(),
            selected_tests=selected,
            pytest_exit_code=exit_code,
            summary="gate passed" if passed else f"pytest failed ({exit_code})",
        )
