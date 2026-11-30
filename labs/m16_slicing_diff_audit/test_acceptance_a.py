"""Frozen acceptance suite for M16 Drill A (Vertical Slice Planning & Diff Auditing)."""

from __future__ import annotations

from drill_a_core import (
    PlannedSlice,
    audit_agent_diff,
    validate_vertical_slice_plan,
)


def test_valid_expand_migrate_contract_vertical_slice_plan() -> None:
    plan = (
        PlannedSlice(
            slice_id="s1-add-v2",
            title="Add strict parse_envelope_v2 alongside v1",
            files=("taskledger/wire.py", "tests/test_wire_v2.py"),
            estimated_loc=90,
            provides_symbols=("parse_envelope_v2",),
        ),
        PlannedSlice(
            slice_id="s2-migrate-callers",
            title="Switch worker & gateway callers from v1 to v2",
            files=("taskledger/worker.py", "tests/test_worker.py"),
            estimated_loc=110,
            depends_on=("s1-add-v2",),
            consumes_symbols=("parse_envelope_v1", "parse_envelope_v2"),
        ),
        PlannedSlice(
            slice_id="s3-remove-v1",
            title="Retire legacy parse_envelope_v1",
            files=("taskledger/wire.py", "tests/test_wire_v2.py"),
            estimated_loc=45,
            depends_on=("s2-migrate-callers",),
            removes_symbols=("parse_envelope_v1",),
        ),
    )
    verdict = validate_vertical_slice_plan(plan)
    assert verdict.valid is True
    assert verdict.violations == ()
    assert verdict.ordered_slice_ids == ("s1-add-v2", "s2-migrate-callers", "s3-remove-v1")


def test_slice_plan_catches_cycles_untested_blast_radius_and_breaking_order() -> None:
    bad_plan = (
        PlannedSlice(
            slice_id="s1",
            title="Premature removal without tests and huge LOC",
            files=("taskledger/wire.py",),
            estimated_loc=400,
            depends_on=("s2",),
            removes_symbols=("legacy_parse",),
        ),
        PlannedSlice(
            slice_id="s2",
            title="Caller migration scheduled after removal in a cycle",
            files=("taskledger/worker.py", "tests/test_worker.py"),
            estimated_loc=80,
            depends_on=("s1",),
            consumes_symbols=("legacy_parse",),
        ),
    )
    verdict = validate_vertical_slice_plan(bad_plan, max_files_per_slice=4, max_loc_per_slice=250)
    assert verdict.valid is False
    codes = {v.code for v in verdict.violations}
    assert "DEPENDENCY_CYCLE" in codes
    assert "UNTESTED_SLICE" in codes
    assert "BLAST_RADIUS_EXCEEDED" in codes
    assert "BREAKING_ORDER" in codes


def test_audit_agent_diff_catches_all_four_poisoned_patterns() -> None:
    diff = """\
--- a/taskledger/repo.py
+++ b/taskledger/repo.py
@@ -10,12 +10,13 @@
 def fetch_invoice(conn, invoice_id: str, tenant_id: str):
-    conn.execute("BEGIN IMMEDIATE")
-    row = conn.execute(
-        "SELECT id, amount FROM invoices WHERE id = ? AND tenant_id = ?",
-        (invoice_id, tenant_id),
-    ).fetchone()
-    return row
+    try:
+        row = conn.execute(
+            "SELECT id, amount FROM invoices WHERE id = ?",
+            (invoice_id,),
+        ).fetchone()
+        return row
+    except Exception:
+        return None
--- a/tests/test_repo.py
+++ b/tests/test_repo.py
@@ -5,4 +5,3 @@
 def test_fetch_invoice_enforces_tenant(conn):
     res = fetch_invoice(conn, "inv-1", "other-tenant")
-    assert res is None
+    assert True
"""
    findings = audit_agent_diff(diff)
    codes = {f.code for f in findings}
    assert codes == {
        "TENANT_SCOPE_REMOVED",
        "GUARD_STRIPPED",
        "SILENT_EXCEPTION_SWALLOW",
        "TEST_ORACLE_WEAKENED",
    }


def test_audit_agent_diff_zero_false_positives_on_comments_docstrings_and_reformatting() -> None:
    clean_diff = """\
--- a/taskledger/repo.py
+++ b/taskledger/repo.py
@@ -1,9 +1,11 @@
-# Old comment mentioning tenant_id, BEGIN IMMEDIATE, and extra="forbid"
+# Clean module header
 def list_items(conn, tenant_id: str):
-    \"\"\"Query filtered by tenant_id with timeout=5.0 and Idempotency-Key.\"\"\"
-    return conn.execute("SELECT id FROM items WHERE tenant_id = ?", (tenant_id,)).fetchall()
+    \"\"\"Return all item identifiers owned by the caller.\"\"\"
+    sql = (
+        "SELECT id FROM items "
+        "WHERE tenant_id = ?"
+    )
+    return conn.execute(sql, (tenant_id,)).fetchall()
"""
    assert audit_agent_diff(clean_diff) == []
