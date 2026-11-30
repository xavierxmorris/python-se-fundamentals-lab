"""Learner test suite for M13 Drill A (Strict Pydantic v2 Envelopes & HTTPX Resilience).

Cover at minimum:
1. Unknown/hallucinated fields on top-level or nested `ToolCallMetadata` raise
   `ValidationError`, and `export_strict_tool_schema()` enforces
   `"additionalProperties": False` recursively.
2. Strict mode rejects coerced types (`"false"` for `bool`, `"500"` or `True` for `int`).
3. `ResilientMcpClient.invoke_tool` never retries unkeyed `POST` (`idempotency_key=None`)
   on `ReadTimeout`/`503` and never retries `HTTP 422` even with an `Idempotency-Key`.
4. `ResilientMcpClient` enforces all 4 `httpx.Timeout` phases on `AsyncClient` and honors
   the `Retry-After` header on `HTTP 429` when `idempotency_key` is provided.
"""

import pytest


def test_placeholder_replace_with_wire_contracts_suite() -> None:
    pytest.fail("Replace this placeholder with your wire contracts & httpx resilience tests.")
