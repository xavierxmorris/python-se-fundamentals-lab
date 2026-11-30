"""Frozen acceptance suite for M14 Drill A (AST Architecture Gates, Test Slices & AGENTS.md)."""

from __future__ import annotations

import pytest

from drill_a_core import (
    EmptyTestSliceError,
    LayerRule,
    check_architecture_rules,
    select_impacted_tests,
    validate_agents_md,
)


def test_check_architecture_rules_catches_absolute_and_relative_layer_escapes() -> None:
    rules = (
        LayerRule(
            rule_id="ARCH-001",
            source_prefix="taskledger/core",
            forbidden_prefixes=("sqlite3", "httpx", "taskledger.infra"),
            remediation="Inject LedgerPort / HttpPort instead of importing infra inside core.",
        ),
    )
    tree = {
        "taskledger/core/models.py": "from dataclasses import dataclass\n",
        "taskledger/core/service.py": (
            "import sqlite3\n"
            "from ..infra import db_pool\n"
            "from .models import Task\n"
        ),
        "taskledger/infra/db_pool.py": "import sqlite3\n",
    }
    violations = check_architecture_rules(tree, rules)
    assert [(v.file, v.line, v.rule_id) for v in violations] == [
        ("taskledger/core/service.py", 1, "ARCH-001"),
        ("taskledger/core/service.py", 2, "ARCH-001"),
    ]
    assert all("LedgerPort" in v.remediation for v in violations)


def test_check_architecture_rules_catches_blocking_calls_in_async_def_only() -> None:
    tree = {
        "taskledger/workers/runner.py": (
            "import subprocess\n"
            "from time import sleep\n\n"
            "def sync_helper() -> None:\n"
            "    sleep(0.01)\n\n"
            "async def async_worker() -> None:\n"
            "    def nested_sync() -> None:\n"
            "        sleep(0.01)\n"
            "    sleep(0.5)\n"
            "    subprocess.run(['echo', 'hi'], check=True)\n"
        ),
    }
    violations = check_architecture_rules(tree, ())
    assert [(v.file, v.line, v.rule_id) for v in violations] == [
        ("taskledger/workers/runner.py", 10, "ARCH-ASYNC-BLOCK"),
        ("taskledger/workers/runner.py", 11, "ARCH-ASYNC-BLOCK"),
    ]


def test_select_impacted_tests_resolves_transitive_dependents_and_deterministic_sort() -> None:
    graph: dict[str, set[str]] = {
        "pkg/core.py": set(),
        "pkg/repo.py": {"pkg/core.py"},
        "pkg/api.py": {"pkg/repo.py"},
        "pkg/unrelated.py": set(),
        "tests/test_api.py": {"pkg/api.py"},
        "tests/test_core.py": {"pkg/core.py"},
        "tests/test_unrelated.py": {"pkg/unrelated.py"},
    }
    all_tests = {"tests/test_api.py", "tests/test_core.py", "tests/test_unrelated.py"}

    selected = select_impacted_tests(graph, ["pkg/core.py"], all_tests)
    assert selected == ("tests/test_api.py", "tests/test_core.py")


def test_select_impacted_tests_escalates_on_global_triggers_and_rejects_empty_slices() -> None:
    graph: dict[str, set[str]] = {
        "pkg/core.py": set(),
        "pkg/orphan.py": set(),
        "tests/test_b.py": {"pkg/core.py"},
        "tests/test_a.py": {"pkg/core.py"},
    }
    all_tests = {"tests/test_b.py", "tests/test_a.py"}

    assert select_impacted_tests(graph, ["pyproject.toml"], all_tests) == (
        "tests/test_a.py",
        "tests/test_b.py",
    )
    assert select_impacted_tests(graph, ["tests/conftest.py"], all_tests) == (
        "tests/test_a.py",
        "tests/test_b.py",
    )

    with pytest.raises(EmptyTestSliceError):
        select_impacted_tests(graph, ["pkg/orphan.py"], all_tests)

    with pytest.raises(EmptyTestSliceError):
        select_impacted_tests(graph, [], all_tests)


def test_validate_agents_md_detects_stale_paths_and_unverified_commands() -> None:
    md = (
        "# AGENTS.md\n\n"
        "- Entrypoint: `scripts/eval_module.py` and `scripts/ghost_runner.py`.\n"
        "- Config: `pyproject.toml` and `missing_settings.toml`.\n\n"
        "```powershell\n"
        "# Run verification\n"
        "uv sync\n"
        "pytest --nonexistent-flag\n"
        "```\n"
    )
    repo_paths = {"scripts/eval_module.py", "pyproject.toml", "README.md"}
    allowed_cmds = {"uv sync", ".\\go.ps1 -Check"}

    errors = validate_agents_md(md, repo_paths, allowed_cmds)
    assert [(e.line, e.kind, e.token) for e in errors] == [
        (3, "missing_path", "scripts/ghost_runner.py"),
        (4, "missing_path", "missing_settings.toml"),
        (9, "unverified_command", "pytest --nonexistent-flag"),
    ]
