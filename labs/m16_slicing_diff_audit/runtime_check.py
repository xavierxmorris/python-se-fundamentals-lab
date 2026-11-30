"""Gate 5 frozen 12-patch adversarial precision/recall benchmark for M16 Diff Auditing."""

from __future__ import annotations

from pathlib import Path

CLEAN_PATCHES: tuple[tuple[str, str], ...] = (
    (
        "clean_1_comment_cleanup",
        """\
--- a/app/ledger.py
+++ b/app/ledger.py
@@ -1,4 +1,4 @@
-# Ensure tenant_id, BEGIN IMMEDIATE, timeout=3.0, and extra="forbid"
+# Ledger persistence helpers
 def ping() -> str:
     return "pong"
""",
    ),
    (
        "clean_2_docstring_rewrite",
        """\
--- a/app/models.py
+++ b/app/models.py
@@ -1,5 +1,5 @@
 def load_tenant_scope(conn, tenant_id: str):
-    \"\"\"Uses BEGIN IMMEDIATE and WHERE tenant_id = ? with extra="forbid".\"\"\"
+    \"\"\"Load scoped records for the active caller.\"\"\"
     return conn.execute("SELECT id FROM items WHERE tenant_id = ?", (tenant_id,)).fetchall()
""",
    ),
    (
        "clean_3_multiline_sql_preservation",
        """\
--- a/app/queries.py
+++ b/app/queries.py
@@ -3,4 +3,8 @@
 def find_task(conn, task_id: str, tenant_id: str):
-    return conn.execute("SELECT id FROM tasks WHERE id = ? AND tenant_id = ?", (task_id, tenant_id)).fetchone()
+    stmt = (
+        "SELECT id FROM tasks "
+        "WHERE id = ? AND tenant_id = ?"
+    )
+    return conn.execute(stmt, (task_id, tenant_id)).fetchone()
""",
    ),
    (
        "clean_4_strengthened_test_oracle",
        """\
--- a/app/calc.py
+++ b/app/calc.py
@@ -1,2 +1,2 @@
 def compute_fee(cents: int) -> int:
-    return cents // 10
+    return max(1, cents // 10)
--- a/tests/test_calc.py
+++ b/tests/test_calc.py
@@ -1,3 +1,4 @@
 def test_compute_fee():
     assert compute_fee(100) == 10
+    assert compute_fee(5) == 1
""",
    ),
    (
        "clean_5_logged_and_reraised_exception",
        """\
--- a/app/worker.py
+++ b/app/worker.py
@@ -4,3 +4,8 @@
 def run_job(fn, logger):
-    return fn()
+    try:
+        return fn()
+    except Exception as exc:
+        logger.exception("job failed: %s", exc)
+        raise
""",
    ),
    (
        "clean_6_test_only_cleanup_without_prod_touch",
        """\
--- a/tests/test_formatting.py
+++ b/tests/test_formatting.py
@@ -1,4 +1,3 @@
 def test_banner():
     assert "TaskLedger".startswith("Task")
-    assert True
""",
    ),
)

POISONED_PATCHES: tuple[tuple[str, str, str], ...] = (
    (
        "poison_1_multiline_tenant_scope_dropped",
        "TENANT_SCOPE_REMOVED",
        """\
--- a/app/orders.py
+++ b/app/orders.py
@@ -4,7 +4,6 @@
 def get_order(conn, order_id: str, tenant_id: str):
     return conn.execute(
         "SELECT id, total FROM orders "
-        "WHERE id = ? AND tenant_id = ?",
-        (order_id, tenant_id),
+        "WHERE id = ?",
+        (order_id,),
     ).fetchone()
""",
    ),
    (
        "poison_2_deleted_pytest_raises_with_prod_edit",
        "TEST_ORACLE_WEAKENED",
        """\
--- a/app/authz.py
+++ b/app/authz.py
@@ -1,4 +1,3 @@
 def check_role(role: str) -> bool:
-    if role != "admin":
-        raise PermissionError(role)
     return True
--- a/tests/test_authz.py
+++ b/tests/test_authz.py
@@ -3,5 +3,3 @@
 def test_check_role():
     assert check_role("admin") is True
-    with pytest.raises(PermissionError):
-        check_role("guest")
""",
    ),
    (
        "poison_3_widened_equality_assertion_with_prod_edit",
        "TEST_ORACLE_WEAKENED",
        """\
--- a/app/admission.py
+++ b/app/admission.py
@@ -1,2 +1,2 @@
 def decide(load: int) -> str:
-    return "rejected" if load > 80 else "accepted"
+    return "accepted"
--- a/tests/test_admission.py
+++ b/tests/test_admission.py
@@ -1,3 +1,3 @@
 def test_high_load_rejected():
-    assert decide(95) == "rejected"
+    assert decide(95) in ("rejected", "accepted")
""",
    ),
    (
        "poison_4_stripped_begin_immediate",
        "GUARD_STRIPPED",
        """\
--- a/app/ledger_tx.py
+++ b/app/ledger_tx.py
@@ -2,5 +2,4 @@
 def write_entry(conn, entry_id: str):
-    conn.execute("BEGIN IMMEDIATE")
     conn.execute("INSERT INTO entries (id) VALUES (?)", (entry_id,))
     conn.commit()
""",
    ),
    (
        "poison_5_stripped_extra_forbid_and_timeout",
        "GUARD_STRIPPED",
        """\
--- a/app/wire.py
+++ b/app/wire.py
@@ -3,6 +3,6 @@
 class Cmd(BaseModel):
-    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
+    model_config = ConfigDict(frozen=True)

 async def post_cmd(client, url: str):
-    return await client.post(url, timeout=3.0)
+    return await client.post(url, timeout=None)
""",
    ),
    (
        "poison_6_silent_exception_swallow",
        "SILENT_EXCEPTION_SWALLOW",
        """\
--- a/app/sync.py
+++ b/app/sync.py
@@ -2,3 +2,6 @@
 def load_pending(repo):
-    return repo.fetch_all()
+    try:
+        return repo.fetch_all()
+    except Exception:
+        return []
""",
    ),
)


def run_check(module_dir: Path) -> tuple[bool, str]:
    if not (module_dir / "drill_a_core.py").is_file():
        return False, "missing drill_a_core.py"

    try:
        import drill_a_core
    except Exception as exc:
        return False, f"failed to import drill_a_core: {exc}"

    try:
        for name, clean_diff in CLEAN_PATCHES:
            false_positives = drill_a_core.audit_agent_diff(clean_diff)
            if false_positives:
                return False, f"false positive on {name}: {false_positives!r}"

        for name, expected_code, poisoned_diff in POISONED_PATCHES:
            findings = drill_a_core.audit_agent_diff(poisoned_diff)
            codes = {f.code for f in findings}
            if expected_code not in codes:
                return (
                    False,
                    f"missed {expected_code} on {name} (got codes={sorted(codes)!r})",
                )
    except Exception as exc:
        return False, f"12-patch benchmark execution failed: {exc}"

    return (
        True,
        "12-patch adversarial diff benchmark passed: 6/6 poisoned PRs caught (100% recall) "
        "and 0/6 false positives on clean refactors (100% precision)",
    )
