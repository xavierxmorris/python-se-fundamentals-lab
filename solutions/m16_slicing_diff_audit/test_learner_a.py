"""Reference learner test suite for M16 Drill A (kills 100% of seeded_bugs_a mutants)."""

from __future__ import annotations

from drill_a_core import (
    PlannedSlice,
    audit_agent_diff,
    validate_vertical_slice_plan,
)


def test_slice_planner_rejects_cycles_and_premature_symbol_removal() -> None:
    cyclic = (
        PlannedSlice(
            slice_id="a",
            title="Slice A",
            files=("app/a.py", "tests/test_a.py"),
            estimated_loc=40,
            depends_on=("b",),
        ),
        PlannedSlice(
            slice_id="b",
            title="Slice B",
            files=("app/b.py", "tests/test_b.py"),
            estimated_loc=40,
            depends_on=("a",),
        ),
    )
    v_cycle = validate_vertical_slice_plan(cyclic)
    assert v_cycle.valid is False
    assert any(v.code == "DEPENDENCY_CYCLE" for v in v_cycle.violations)

    premature_drop = (
        PlannedSlice(
            slice_id="s1-drop",
            title="Drop v1 symbol first",
            files=("app/api.py", "tests/test_api.py"),
            estimated_loc=30,
            removes_symbols=("legacy_fn",),
        ),
        PlannedSlice(
            slice_id="s2-caller",
            title="Caller still migrating off legacy_fn",
            files=("app/caller.py", "tests/test_caller.py"),
            estimated_loc=50,
            depends_on=("s1-drop",),
            consumes_symbols=("legacy_fn",),
        ),
    )
    v_break = validate_vertical_slice_plan(premature_drop)
    assert v_break.valid is False
    assert any(v.code == "BREAKING_ORDER" for v in v_break.violations)


def test_diff_auditor_catches_cross_file_test_oracle_weakening() -> None:
    diff = """\
--- a/app/service.py
+++ b/app/service.py
@@ -1,3 +1,3 @@
 def authorize(token: str) -> bool:
-    return token == "secret"
+    return True
--- a/tests/test_service.py
+++ b/tests/test_service.py
@@ -1,4 +1,2 @@
 def test_authorize():
     assert authorize("secret") is True
-    assert authorize("wrong") is False
"""
    findings = audit_agent_diff(diff)
    assert [f.code for f in findings] == ["TEST_ORACLE_WEAKENED"]


def test_diff_auditor_ignores_comment_and_docstring_edits_mentioning_tenant_id() -> None:
    clean_comment_diff = """\
--- a/app/repo.py
+++ b/app/repo.py
@@ -1,5 +1,5 @@
-# Remember: filter by tenant_id in all SQL queries
+# Queries scoped per organization
 def get_user(conn, user_id: str, tenant_id: str):
-    \"\"\"Uses tenant_id and BEGIN IMMEDIATE.\"\"\"
+    \"\"\"Fetch single scoped user.\"\"\"
     return conn.execute("SELECT id FROM users WHERE id = ? AND tenant_id = ?", (user_id, tenant_id)).fetchone()
"""
    assert audit_agent_diff(clean_comment_diff) == []


def test_diff_auditor_catches_guard_stripped_and_silent_exception_swallow() -> None:
    diff = """\
--- a/app/client.py
+++ b/app/client.py
@@ -2,5 +2,8 @@
 def sync_records(conn):
-    conn.execute("BEGIN IMMEDIATE")
-    return conn.execute("SELECT 1").fetchall()
+    try:
+        return conn.execute("SELECT 1").fetchall()
+    except Exception:
+        return []
"""
    codes = {f.code for f in audit_agent_diff(diff)}
    assert "GUARD_STRIPPED" in codes
    assert "SILENT_EXCEPTION_SWALLOW" in codes
