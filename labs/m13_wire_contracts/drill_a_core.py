"""M13 Drill A (Cold-Turkey Core): Strict Pydantic v2 Wire Envelopes & Resilient HTTPX Client.

Implement the following public surface without reading acceptance tests:

1. Exceptions:
   - `class WireContractError(Exception)`
   - `class NonRetryableWireError(WireContractError)` storing `status_code: int`
   - `class WireRetryExhaustedError(WireContractError)`

2. Strict frozen Pydantic v2 models (`ConfigDict(strict=True, extra="forbid", frozen=True)`):
   - `ToolCallMetadata`:
       * `tenant_id: Annotated[str, Field(min_length=1)]`
       * `timeout_ms: Annotated[int, Field(ge=100, le=120_000)]`
       * `dry_run: bool = False`
       * `tags: tuple[str, ...] = ()`
   - `McpToolCallRequest`:
       * `kind: Literal["tool_call"] = "tool_call"`
       * `request_id: Annotated[str, Field(min_length=1)]`
       * `tool_name: Annotated[str, Field(min_length=1)]`
       * `args: tuple[str, ...] = ()`
       * `metadata: ToolCallMetadata`
   - `McpToolSuccess`:
       * `kind: Literal["tool_success"] = "tool_success"`
       * `request_id: Annotated[str, Field(min_length=1)]`
       * `output_lines: tuple[str, ...] = ()`
       * `duration_ms: Annotated[int, Field(ge=0)]`
   - `McpToolFailure`:
       * `kind: Literal["tool_failure"] = "tool_failure"`
       * `request_id: Annotated[str, Field(min_length=1)]`
       * `error_code: Annotated[str, Field(min_length=1)]`
       * `retryable: bool`
   - Discriminated union:
       `type McpWireEnvelope = Annotated[McpToolCallRequest | McpToolSuccess | McpToolFailure, Field(discriminator="kind")]`

3. Schema & Timeout Helpers:
   - `parse_wire_envelope(raw_json: bytes | str) -> McpToolCallRequest | McpToolSuccess | McpToolFailure`:
       * Validates `raw_json` via `TypeAdapter(McpWireEnvelope).validate_json(..., strict=True)`.
   - `export_strict_tool_schema() -> dict[str, object]`:
       * Exports the JSON Schema for `McpWireEnvelope` and recursively guarantees every
         JSON Schema object node (`"type": "object"` or containing `"properties"`) sets
         `"additionalProperties": False`.
   - `build_strict_timeout(*, connect: float = 2.0, read: float = 5.0, write: float = 5.0, pool: float = 2.0) -> httpx.Timeout`:
       * Rejects `bool`, `<= 0`, or non-finite values on any phase with `WireContractError`,
         returning an explicit 4-phase `httpx.Timeout`.

4. `class ResilientMcpClient`:
   - `__init__(self, client: httpx.AsyncClient, *, max_retries: int = 2, base_backoff_sec: float = 0.05, sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None`:
       * Validates `max_retries >= 0` and finite `base_backoff_sec >= 0.0` (rejecting `bool`
         with `ValueError`).
       * Validates `client.timeout` defines explicit finite `> 0` floats/ints on all four
         phases (`connect`, `read`, `write`, `pool`), raising `WireContractError` otherwise.
   - `async def invoke_tool(self, url: str, request: McpToolCallRequest, *, idempotency_key: str | None) -> McpToolSuccess | McpToolFailure`:
       * If `idempotency_key is not None`, requires non-empty `idempotency_key.strip()`
         (else `ValueError`) and sends `"Idempotency-Key": idempotency_key`.
       * Sends `POST` JSON bytes (`request.model_dump_json().encode("utf-8")`).
       * Retries up to `max_retries` ONLY when `idempotency_key is not None`:
         - `HTTP 429`: sleeps `float(Retry-After)` when header is a valid finite `>= 0`
           number, else exponential backoff `base_backoff_sec * (2 ** attempt)`.
         - `HTTP 502 / 503 / 504` or `httpx.ConnectTimeout` / `httpx.ReadTimeout`:
           sleeps `base_backoff_sec * (2 ** attempt)`.
         - Raises `WireRetryExhaustedError` once transient attempts are exhausted (or after
           attempt 1 when `idempotency_key is None`).
       * Never retries `4xx` other than `429` (`400`, `401`, `403`, `404`, `422`, ...):
         raises `NonRetryableWireError(resp.status_code)` immediately.
       * Parses `HTTP 200` via `parse_wire_envelope`; raises `WireContractError` if invalid,
         if response is a `McpToolCallRequest`, or if `request_id` does not match.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field


class WireContractError(Exception):
    """Raised when a wire schema, response contract, or client timeout invariant is violated."""


class NonRetryableWireError(WireContractError):
    """Raised immediately on non-retryable 4xx client errors (400, 401, 403, 422, etc.)."""

    def __init__(self, status_code: int, message: str = "") -> None:
        self.status_code = status_code
        super().__init__(message or f"Non-retryable HTTP status {status_code}")


class WireRetryExhaustedError(WireContractError):
    """Raised when transient wire failures exceed allowed idempotent retry budget."""


class ToolCallMetadata(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    tenant_id: Annotated[str, Field(min_length=1)]
    timeout_ms: Annotated[int, Field(ge=100, le=120_000)]
    dry_run: bool = False
    tags: tuple[str, ...] = ()


class McpToolCallRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    kind: Literal["tool_call"] = "tool_call"
    request_id: Annotated[str, Field(min_length=1)]
    tool_name: Annotated[str, Field(min_length=1)]
    args: tuple[str, ...] = ()
    metadata: ToolCallMetadata


class McpToolSuccess(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    kind: Literal["tool_success"] = "tool_success"
    request_id: Annotated[str, Field(min_length=1)]
    output_lines: tuple[str, ...] = ()
    duration_ms: Annotated[int, Field(ge=0)]


class McpToolFailure(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    kind: Literal["tool_failure"] = "tool_failure"
    request_id: Annotated[str, Field(min_length=1)]
    error_code: Annotated[str, Field(min_length=1)]
    retryable: bool


type McpWireEnvelope = Annotated[
    McpToolCallRequest | McpToolSuccess | McpToolFailure,
    Field(discriminator="kind"),
]


def parse_wire_envelope(
    raw_json: bytes | str,
) -> McpToolCallRequest | McpToolSuccess | McpToolFailure:
    raise NotImplementedError("Implement parse_wire_envelope in drill_a_core.py")


def export_strict_tool_schema() -> dict[str, object]:
    raise NotImplementedError("Implement export_strict_tool_schema in drill_a_core.py")


def build_strict_timeout(
    *,
    connect: float = 2.0,
    read: float = 5.0,
    write: float = 5.0,
    pool: float = 2.0,
) -> httpx.Timeout:
    raise NotImplementedError("Implement build_strict_timeout in drill_a_core.py")


class ResilientMcpClient:
    """Resilient MCP client enforcing 4-phase timeouts and idempotency-gated retries."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        max_retries: int = 2,
        base_backoff_sec: float = 0.05,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._max_retries = max_retries
        self._base_backoff_sec = base_backoff_sec
        self._sleep_fn = sleep_fn

    async def invoke_tool(
        self,
        url: str,
        request: McpToolCallRequest,
        *,
        idempotency_key: str | None,
    ) -> McpToolSuccess | McpToolFailure:
        raise NotImplementedError("Implement invoke_tool in drill_a_core.py")
