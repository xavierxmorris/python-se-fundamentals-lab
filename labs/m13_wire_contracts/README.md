# M13 · Wire Contracts: `Pydantic v2` Strict Schemas & `httpx` Resilience

## Entry Contract

Across HTTP APIs and MCP tool boundaries, static `pyright` types vanish on the wire. Coding agents routinely ship lax `Pydantic` models that coerce `"false"` to `True` or silently drop hallucinated tool keys (`extra="ignore"`), instantiate `httpx.AsyncClient` without per-phase timeouts or proper lifecycle closure, and retry non-idempotent `POST` requests or `HTTP 422` validation errors. This module drills **strict frozen `Pydantic v2` discriminated unions**, **recursive strict JSON Schemas (`"additionalProperties": false`)**, **4-phase `httpx.Timeout` enforcement**, and **idempotency-gated retry policies**.

### Exported Surface (`drill_a_core.py` — Cold-Turkey Core, AI OFF)

- Exceptions:
  - `WireContractError(Exception)`
  - `NonRetryableWireError(WireContractError)` (`status_code: int`)
  - `WireRetryExhaustedError(WireContractError)`
- Strict frozen Pydantic v2 models (`ConfigDict(strict=True, extra="forbid", frozen=True)`):
  - `ToolCallMetadata(tenant_id: str, timeout_ms: int, dry_run: bool = False, tags: tuple[str, ...] = ())`
  - `McpToolCallRequest(kind: Literal["tool_call"] = "tool_call", request_id: str, tool_name: str, args: tuple[str, ...] = (), metadata: ToolCallMetadata)`
  - `McpToolSuccess(kind: Literal["tool_success"] = "tool_success", request_id: str, output_lines: tuple[str, ...] = (), duration_ms: int)`
  - `McpToolFailure(kind: Literal["tool_failure"] = "tool_failure", request_id: str, error_code: str, retryable: bool)`
  - `type McpWireEnvelope = Annotated[McpToolCallRequest | McpToolSuccess | McpToolFailure, Field(discriminator="kind")]`
- Wire helpers:
  - `parse_wire_envelope(raw_json: bytes | str) -> McpToolCallRequest | McpToolSuccess | McpToolFailure`
  - `export_strict_tool_schema() -> dict[str, object]`
  - `build_strict_timeout(*, connect: float = 2.0, read: float = 5.0, write: float = 5.0, pool: float = 2.0) -> httpx.Timeout`
- `class ResilientMcpClient`:
  - `__init__(self, client: httpx.AsyncClient, *, max_retries: int = 2, base_backoff_sec: float = 0.05, sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None`
  - `async def invoke_tool(self, url: str, request: McpToolCallRequest, *, idempotency_key: str | None) -> McpToolSuccess | McpToolFailure`

### Exported Surface (`drill_b_ai_adapter.py` — Spec-First AI Pair)

- `WebhookEvent`, `parse_webhook_event(raw_json: bytes | str) -> WebhookEvent`, and `LegacyWebhookBridge`.
- Remediate silent unknown-field dropping, mutable `list` state stored on a `frozen=True` `BaseModel`, leaked unclosed `httpx.AsyncClient` transports, and wasteful `HTTP 422` retries.

## Workflow

1. **Drill A (AI OFF):** Implement `drill_a_core.py` from its docstring contract, then write tests in `test_learner_a.py` (covering `extra="forbid"`, strict bool/int rejection, `Idempotency-Key` retry gating, zero retries on `422`, `429 Retry-After`, and 4-phase timeout validation) to kill 100% of mutants in `seeded_bugs_a.py`.
2. **Drill B (Spec-First AI Pair):** Audit `drill_b_ai_adapter.py` against `test_acceptance_b.py` and fix all four schema, mutability, client lifecycle, and retry bugs.

## Evaluation Commands

```powershell
.\go.ps1 -Module m13
uv run --no-sync python scripts/eval_module.py m13
```
