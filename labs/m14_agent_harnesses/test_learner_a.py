"""Learner test suite for M14 Drill A (AST Architecture Gates, Test Slices & AGENTS.md).

Cover at minimum:
1. `check_architecture_rules` catches relative `ImportFrom` layer escapes (e.g.,
   `from ..infra import db` inside `taskledger/core/service.py`) AND `time.sleep` /
   `subprocess.run` inside `async def`.
2. `select_impacted_tests` resolves multi-hop transitive reverse dependencies
   (`core.py -> service.py -> test_service.py`), not just direct 1-hop importers.
3. `select_impacted_tests` raises `EmptyTestSliceError` when zero tests match instead of
   silently returning `()`.
4. `select_impacted_tests` escalates to the full sorted `all_tests` suite when global
   triggers (`pyproject.toml`, `conftest.py`, `tests/conftest.py`) change, and
   `validate_agents_md` flags stale paths and unverified commands.
"""

import pytest


def test_placeholder_replace_with_agent_harnesses_suite() -> None:
    pytest.fail("Replace this placeholder with your agent harnesses test suite.")
