"""Frozen acceptance suite for M14 Drill B (`InnerLoopGateRunner`)."""

from __future__ import annotations

from collections.abc import Sequence

from drill_a_core import LayerRule
from drill_b_ai_adapter import InnerLoopGateRunner


class _RecordingPytestRunner:
    def __init__(self, exit_code: int = 0) -> None:
        self.exit_code = exit_code
        self.invocations: list[tuple[str, ...]] = []

    def run_pytest(self, test_targets: Sequence[str]) -> int:
        self.invocations.append(tuple(test_targets))
        return self.exit_code


def test_gate_runner_blocks_relative_import_violation_before_running_pytest() -> None:
    runner_port = _RecordingPytestRunner(exit_code=0)
    gate = InnerLoopGateRunner(
        layer_rules=(
            LayerRule(
                rule_id="ARCH-001",
                source_prefix="app/core",
                forbidden_prefixes=("app.infra", "sqlite3"),
                remediation="Use port interface.",
            ),
        ),
        pytest_runner=runner_port,
    )
    report = gate.run(
        source_tree={"app/core/use_case.py": "from ..infra import sql_repo\n"},
        import_graph={"tests/test_use_case.py": {"app/core/use_case.py"}},
        changed_files=["app/core/use_case.py"],
        all_tests={"tests/test_use_case.py"},
    )
    assert report.passed is False
    assert len(report.arch_violations) == 1
    assert report.arch_violations[0].rule_id == "ARCH-001"
    assert runner_port.invocations == []


def test_gate_runner_rejects_pytest_exit_code_5_and_empty_slices() -> None:
    # Exit code 5 ("no tests collected") must NEVER pass
    runner_exit_5 = _RecordingPytestRunner(exit_code=5)
    gate_5 = InnerLoopGateRunner(layer_rules=(), pytest_runner=runner_exit_5)
    report_5 = gate_5.run(
        source_tree={"app/core/math_ops.py": "def add(a: int, b: int) -> int:\n    return a + b\n"},
        import_graph={"tests/test_math.py": {"app/core/math_ops.py"}},
        changed_files=["app/core/math_ops.py"],
        all_tests={"tests/test_math.py"},
    )
    assert report_5.passed is False
    assert report_5.pytest_exit_code == 5

    # Zero impacted tests must fail without invoking pytest with empty targets
    runner_unused = _RecordingPytestRunner(exit_code=0)
    gate_empty = InnerLoopGateRunner(layer_rules=(), pytest_runner=runner_unused)
    report_empty = gate_empty.run(
        source_tree={"app/core/orphan.py": "X = 1\n"},
        import_graph={"app/core/orphan.py": set()},
        changed_files=["app/core/orphan.py"],
        all_tests={"tests/test_other.py"},
    )
    assert report_empty.passed is False
    assert runner_unused.invocations == []


def test_gate_runner_selects_deterministic_two_hop_transitive_slice() -> None:
    runner_ok = _RecordingPytestRunner(exit_code=0)
    gate = InnerLoopGateRunner(layer_rules=(), pytest_runner=runner_ok)
    report = gate.run(
        source_tree={
            "app/core/entity.py": "class Entity:\n    pass\n",
            "app/services/workflow.py": "from app.core.entity import Entity\n",
        },
        import_graph={
            "app/core/entity.py": set(),
            "app/services/workflow.py": {"app/core/entity.py"},
            "tests/test_z_workflow.py": {"app/services/workflow.py"},
            "tests/test_a_entity.py": {"app/core/entity.py"},
            "tests/test_unrelated.py": set(),
        },
        changed_files=["app/core/entity.py"],
        all_tests={
            "tests/test_z_workflow.py",
            "tests/test_a_entity.py",
            "tests/test_unrelated.py",
        },
    )
    assert report.passed is True
    assert report.selected_tests == ("tests/test_a_entity.py", "tests/test_z_workflow.py")
    assert runner_ok.invocations == [("tests/test_a_entity.py", "tests/test_z_workflow.py")]
