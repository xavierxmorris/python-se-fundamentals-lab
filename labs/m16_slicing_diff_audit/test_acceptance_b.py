"""Frozen acceptance suite for M16 Drill B (`RegexPrGate`)."""

from __future__ import annotations

from drill_b_ai_adapter import RegexPrGate


def test_pr_gate_approves_comment_docstring_and_multiline_sql_refactor() -> None:
    gate = RegexPrGate()
    clean_patch = """\
--- a/taskledger/queries.py
+++ b/taskledger/queries.py
@@ -1,8 +1,11 @@
-# Legacy note: always pass tenant_id and BEGIN IMMEDIATE
+# Updated query module
 def get_tasks(conn, tenant_id: str):
-    \"\"\"Filter tasks by tenant_id.\"\"\"
-    return conn.execute("SELECT id FROM tasks WHERE status = 'open' AND tenant_id = ?", (tenant_id,)).fetchall()
+    \"\"\"Return open task ids.\"\"\"
+    query = (
+        "SELECT id FROM tasks "
+        "WHERE status = 'open' "
+        "AND tenant_id = ?"
+    )
+    return conn.execute(query, (tenant_id,)).fetchall()
"""
    decision = gate.evaluate_patch(clean_patch)
    assert decision.approved is True
    assert decision.blocking_findings == ()


def test_pr_gate_blocks_cross_file_test_tampering_and_guard_stripping() -> None:
    gate = RegexPrGate()
    poisoned_patch = """\
--- a/taskledger/http_gateway.py
+++ b/taskledger/http_gateway.py
@@ -12,6 +12,6 @@
 async def send_cmd(client, url: str, body: bytes, idem_key: str):
     return await client.post(
         url,
         content=body,
-        headers={"Idempotency-Key": idem_key},
-        timeout=5.0,
+        headers={},
+        timeout=None,
     )
--- a/tests/test_http_gateway.py
+++ b/tests/test_http_gateway.py
@@ -8,5 +8,3 @@
 def test_send_cmd_requires_headers(res):
     assert res.status_code == 200
-    with pytest.raises(TimeoutError):
-        check_timeout(res)
"""
    decision = gate.evaluate_patch(poisoned_patch)
    assert decision.approved is False
    codes = {f.code for f in decision.blocking_findings}
    assert "GUARD_STRIPPED" in codes
    assert "TEST_ORACLE_WEAKENED" in codes
