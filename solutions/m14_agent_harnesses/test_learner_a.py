"""Reference learner test suite for M14 Drill A (kills 100% of seeded_bugs_a mutants)."""

from __future__ import annotations

import pytest

from drill_a_core import (
    EmptyTestSliceError,
    LayerRule,
    check_architecture_rules,
    select_impacted_tests,
    validate_agents_md,
)


def test_catches_relative_imports_and_async_blocking_calls() -> None:
    rule = LayerRule(
        rule_id="ARCH-CORE",
        source_prefix="pkg/core",
        forbidden_prefixes=("pkg.infra", "sqlite3"),
        remediation="Use repository port.",
    )
    tree = {
        "pkg/core/logic.py": (
            "import time\n"
            "from ..infra import store\n\n"
            "async def run_step() -> None:\n"
            "    time.sleep(0.1)\n"
        )
    }
    violations = check_architecture_rules(tree, [rule])
    assert [(v.line, v.rule_id) for v in violations] == [
        (2, "ARCH-CORE"),
        (5, "ARCH-ASYNC-BLOCK"),
    ]


def test_resolves_multi_hop_transitive_test_dependents() -> None:
    graph: dict[str, set[str]] = {
        "pkg/domain.py": set(),
        "pkg/service.py": {"pkg/domain.py"},
        "tests/test_service.py": {"pkg/service.py"},
        "tests/test_other.py": set(),
    }
    all_tests = {"tests/test_service.py", "tests/test_other.py"}
    assert select_impacted_tests(graph, ["pkg/domain.py"], all_tests) == (
        "tests/test_service.py",
    )


def test_raises_empty_test_slice_error_when_zero_tests_match() -> None:
    graph: dict[str, set[str]] = {
        "pkg/isolated.py": set(),
        "tests/test_service.py": {"pkg/service.py"},
    }
    with pytest.raises(EmptyTestSliceError):
        select_impacted_tests(graph, ["pkg/isolated.py"], {"tests/test_service.py"})


def test_escalates_on_global_triggers_and_validates_agents_md() -> None:
    graph: dict[str, set[str]] = {
        "pkg/a.py": set(),
        "tests/test_b.py": {"pkg/a.py"},
        "tests/test_a.py": {"pkg/a.py"},
    }
    all_tests = {"tests/test_a.py", "tests/test_b.py"}
    assert select_impacted_tests(graph, ["conftest.py"], all_tests) == (
        "tests/test_a.py",
        "tests/test_b.py",
    )
    assert select_impacted_tests(graph, ["pyproject.toml"], all_tests) == (
        "tests/test_a.py",
        "tests/test_b.py",
    )

    drift = validate_agents_md(
        "Check `scripts/real.py` and `scripts/missing.py`.\n```sh\nuv test-fake\n```\n",
        {"scripts/real.py"},
        {"uv sync"},
    )
    assert [(d.kind, d.token) for d in drift] == [
        ("missing_path", "scripts/missing.py"),
        ("unverified_command", "uv test-fake"),
    ]
