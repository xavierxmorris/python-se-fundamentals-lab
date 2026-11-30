"""M14 Drill B (Spec-First AI Pair): InnerLoopGateRunner.

WARNING: This AI-generated inner-loop harness runner contains 3 classic defects:
  1. Treats `pytest` exit code `5` (`NO_TESTS_COLLECTED`) as `passed=True` instead of
     failing loudly when a selector collects zero tests.
  2. Uses a naive AST check that ignores relative `ImportFrom` statements (`node.level > 0`),
     allowing `from ..infra import db` inside pure core packages.
  3. Performs only a 1-hop reverse test lookup (missing 2-hop transitive dependents) and
     silently passes empty test targets instead of failing on `EmptyTestSliceError`.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from drill_a_core import ArchViolation, LayerRule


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
        violations: list[ArchViolation] = []
        for path, code in source_tree.items():
            tree = ast.parse(code, filename=path)
            for node in ast.walk(tree):
                imported: str | None = None
                line_no = 0
                if isinstance(node, ast.Import):
                    imported = node.names[0].name
                    line_no = node.lineno
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    imported = node.module
                    line_no = node.lineno
                if imported is None:
                    continue
                for rule in self._layer_rules:
                    if path.startswith(rule.source_prefix) and any(
                        imported.startswith(fp) for fp in rule.forbidden_prefixes
                    ):
                        violations.append(
                            ArchViolation(
                                file=path,
                                line=line_no,
                                rule_id=rule.rule_id,
                                message=f"Forbidden import {imported!r}",
                                remediation=rule.remediation,
                            )
                        )

        if violations:
            return GateRunReport(
                passed=False,
                arch_violations=tuple(violations),
                selected_tests=(),
                pytest_exit_code=-1,
                summary=f"{len(violations)} architecture violation(s)",
            )

        changed_set = set(changed_files)
        selected = [
            imp
            for imp, deps in import_graph.items()
            if imp in all_tests and (deps & changed_set)
        ]
        exit_code = self._pytest_runner.run_pytest(selected)
        passed = exit_code in (0, 5)
        return GateRunReport(
            passed=passed,
            arch_violations=(),
            selected_tests=tuple(selected),
            pytest_exit_code=exit_code,
            summary="gate passed" if passed else f"pytest failed ({exit_code})",
        )
