"""Reference solution for M13 Drill A: Strict Pydantic v2 Envelopes & Resilient HTTPX Client."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal, cast

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError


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

_ENVELOPE_ADAPTER: TypeAdapter[McpWireEnvelope] = TypeAdapter(McpWireEnvelope)


def parse_wire_envelope(
    raw_json: bytes | str,
) -> McpToolCallRequest | McpToolSuccess | McpToolFailure:
    return _ENVELOPE_ADAPTER.validate_json(raw_json, strict=True)


def _enforce_additional_properties_false(node: object) -> None:
    if isinstance(node, dict):
        d = cast(dict[str, object], node)
        if d.get("type") == "object" or "properties" in d:
            d["additionalProperties"] = False
        for val in d.values():
            _enforce_additional_properties_false(val)
    elif isinstance(node, list):
        for item in cast(list[object], node):
            _enforce_additional_properties_false(item)


def export_strict_tool_schema() -> dict[str, object]:
    schema: dict[str, object] = dict(_ENVELOPE_ADAPTER.json_schema())
    _enforce_additional_properties_false(schema)
    return schema


def _validate_positive_phase(name: str, value: float | None) -> float:
    if value is None or isinstance(value, bool) or not math.isfinite(value) or value <= 0.0:
        raise WireContractError(f"Timeout phase {name!r} must be a positive finite float, got {value!r}")
    return float(value)


def build_strict_timeout(
    *,
    connect: float = 2.0,
    read: float = 5.0,
    write: float = 5.0,
    pool: float = 2.0,
) -> httpx.Timeout:
    return httpx.Timeout(
        connect=_validate_positive_phase("connect", connect),
        read=_validate_positive_phase("read", read),
        write=_validate_positive_phase("write", write),
        pool=_validate_positive_phase("pool", pool),
    )


def _parse_retry_after(raw_header: str | None, fallback: float) -> float:
    if raw_header is None:
        return fallback
    try:
        parsed = float(raw_header.strip())
    except ValueError:
        return fallback
    if not math.isfinite(parsed) or parsed < 0.0:
        return fallback
    return parsed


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
        if isinstance(max_retries, bool) or max_retries < 0:
            raise ValueError("max_retries must be an integer >= 0")
        if (
            isinstance(base_backoff_sec, bool)
            or not math.isfinite(base_backoff_sec)
            or base_backoff_sec < 0.0
        ):
            raise ValueError("base_backoff_sec must be a finite float >= 0.0")

        timeout = client.timeout
        _validate_positive_phase("connect", timeout.connect)
        _validate_positive_phase("read", timeout.read)
        _validate_positive_phase("write", timeout.write)
        _validate_positive_phase("pool", timeout.pool)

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
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if idempotency_key is not None:
            if not idempotency_key.strip():
                raise ValueError("idempotency_key must be non-empty when provided")
            headers["Idempotency-Key"] = idempotency_key

        body = request.model_dump_json().encode("utf-8")
        allowed_retries = self._max_retries if idempotency_key is not None else 0

        for attempt in range(allowed_retries + 1):
            default_delay = self._base_backoff_sec * (2**attempt)
            try:
                resp = await self._client.post(url, content=body, headers=headers)
            except (httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
                if attempt < allowed_retries:
                    await self._sleep_fn(default_delay)
                    continue
                raise WireRetryExhaustedError(
                    f"Transport timeout after {attempt + 1} attempt(s)"
                ) from exc

            status = resp.status_code
            if status == 429:
                if attempt < allowed_retries:
                    delay = _parse_retry_after(resp.headers.get("Retry-After"), default_delay)
                    await self._sleep_fn(delay)
                    continue
                raise WireRetryExhaustedError("HTTP 429 rate limit retries exhausted")

            if status in (502, 503, 504):
                if attempt < allowed_retries:
                    await self._sleep_fn(default_delay)
                    continue
                raise WireRetryExhaustedError(
                    f"Transient HTTP {status} retries exhausted after {attempt + 1} attempt(s)"
                )

            if 400 <= status < 500:
                raise NonRetryableWireError(status)

            if status != 200:
                raise WireContractError(f"Unexpected HTTP status {status}")

            try:
                parsed = parse_wire_envelope(resp.content)
            except ValidationError as exc:
                raise WireContractError("Invalid MCP wire response payload") from exc

            if isinstance(parsed, McpToolCallRequest):
                raise WireContractError("Expected MCP tool outcome, received tool_call request")
            if parsed.request_id != request.request_id:
                raise WireContractError(
                    f"Mismatched request_id: expected {request.request_id!r}, got {parsed.request_id!r}"
                )
            return parsed

        raise WireRetryExhaustedError("Exhausted MCP tool invocation attempts")
