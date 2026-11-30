"""Frozen acceptance suite for M13 Drill A (Strict Pydantic v2 Envelopes & HTTPX Resilience)."""

from __future__ import annotations

import asyncio
from typing import cast

import httpx
import pytest
from pydantic import ValidationError

from drill_a_core import (
    McpToolCallRequest,
    McpToolFailure,
    McpToolSuccess,
    NonRetryableWireError,
    ResilientMcpClient,
    ToolCallMetadata,
    WireContractError,
    WireRetryExhaustedError,
    build_strict_timeout,
    export_strict_tool_schema,
    parse_wire_envelope,
)


def _sample_request(req_id: str = "req-1") -> McpToolCallRequest:
    return McpToolCallRequest(
        request_id=req_id,
        tool_name="ledger.query",
        args=("--tenant", "acme"),
        metadata=ToolCallMetadata(
            tenant_id="acme",
            timeout_ms=1500,
            dry_run=False,
            tags=("audit", "v2"),
        ),
    )


def test_parse_wire_envelope_discriminates_all_variants_and_freezes_models() -> None:
    req = parse_wire_envelope(
        b'{"kind":"tool_call","request_id":"r1","tool_name":"ping","args":["a"],'
        b'"metadata":{"tenant_id":"acme","timeout_ms":500,"dry_run":true,"tags":["t1"]}}'
    )
    assert isinstance(req, McpToolCallRequest)
    assert req.args == ("a",)
    assert req.metadata.tags == ("t1",)
    assert req.metadata.dry_run is True

    succ = parse_wire_envelope(
        '{"kind":"tool_success","request_id":"r1","output_lines":["ok"],"duration_ms":12}'
    )
    assert isinstance(succ, McpToolSuccess)
    assert succ.output_lines == ("ok",)

    fail = parse_wire_envelope(
        '{"kind":"tool_failure","request_id":"r1","error_code":"TIMEOUT","retryable":true}'
    )
    assert isinstance(fail, McpToolFailure)
    assert fail.retryable is True

    with pytest.raises(ValidationError):
        req.tool_name = "mutated"  # type: ignore[misc]


def test_rejects_extra_fields_and_lax_coercions() -> None:
    # Hallucinated top-level field
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_success","request_id":"r1","output_lines":[],"duration_ms":5,"extra_field":1}'
        )

    # Hallucinated nested field (`tennant_id` typo)
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_call","request_id":"r1","tool_name":"ping",'
            '"metadata":{"tenant_id":"acme","tennant_id":"evil","timeout_ms":500}}'
        )

    # Lax bool string `"false"` must fail strict validation
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_call","request_id":"r1","tool_name":"ping",'
            '"metadata":{"tenant_id":"acme","timeout_ms":500,"dry_run":"false"}}'
        )

    # Lax int string `"500"` must fail strict validation
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_call","request_id":"r1","tool_name":"ping",'
            '"metadata":{"tenant_id":"acme","timeout_ms":"500"}}'
        )


def test_export_strict_tool_schema_sets_additional_properties_false_recursively() -> None:
    schema = export_strict_tool_schema()
    object_nodes = 0

    def walk(node: object) -> None:
        nonlocal object_nodes
        if isinstance(node, dict):
            d = cast(dict[str, object], node)
            if d.get("type") == "object" or "properties" in d:
                object_nodes += 1
                assert d.get("additionalProperties") is False
            for val in d.values():
                walk(val)
        elif isinstance(node, list):
            for item in cast(list[object], node):
                walk(item)

    walk(schema)
    assert object_nodes >= 4


def test_build_strict_timeout_and_client_reject_missing_phases() -> None:
    t = build_strict_timeout(connect=1.5, read=4.0, write=3.0, pool=1.0)
    assert (t.connect, t.read, t.write, t.pool) == (1.5, 4.0, 3.0, 1.0)

    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(WireContractError):
            build_strict_timeout(connect=bad)

    async def _scenario() -> None:
        async with httpx.AsyncClient(timeout=None) as unguarded:
            with pytest.raises(WireContractError):
                ResilientMcpClient(unguarded)

        partial = httpx.Timeout(5.0, read=None)
        async with httpx.AsyncClient(timeout=partial) as half_guarded:
            with pytest.raises(WireContractError):
                ResilientMcpClient(half_guarded)

    asyncio.run(_scenario())


def test_idempotent_retries_and_retry_after_header_honored() -> None:
    async def _scenario() -> None:
        calls: list[str | None] = []
        sleeps: list[float] = []

        async def record_sleep(delay: float) -> None:
            sleeps.append(delay)

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req.headers.get("Idempotency-Key"))
            n = len(calls)
            if n == 1:
                return httpx.Response(429, headers={"Retry-After": "1.25"})
            if n == 2:
                raise httpx.ReadTimeout("simulated read timeout", request=req)
            return httpx.Response(
                200,
                json={
                    "kind": "tool_success",
                    "request_id": "req-1",
                    "output_lines": ["done"],
                    "duration_ms": 42,
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(
            transport=transport,
            timeout=build_strict_timeout(),
        ) as http_client:
            mcp = ResilientMcpClient(
                http_client,
                max_retries=2,
                base_backoff_sec=0.1,
                sleep_fn=record_sleep,
            )
            res = await mcp.invoke_tool(
                "https://mcp.internal/invoke",
                _sample_request("req-1"),
                idempotency_key="idem-abc-123",
            )
            assert isinstance(res, McpToolSuccess)
            assert res.output_lines == ("done",)
            assert calls == ["idem-abc-123", "idem-abc-123", "idem-abc-123"]
            assert sleeps == pytest.approx([1.25, 0.2])

    asyncio.run(_scenario())


def test_never_retries_unkeyed_post_or_4xx_validation_errors() -> None:
    async def _scenario() -> None:
        unkeyed_calls = 0

        def timeout_handler(req: httpx.Request) -> httpx.Response:
            nonlocal unkeyed_calls
            unkeyed_calls += 1
            assert "Idempotency-Key" not in req.headers
            raise httpx.ReadTimeout("read timed out", request=req)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(timeout_handler),
            timeout=build_strict_timeout(),
        ) as client_1:
            mcp_1 = ResilientMcpClient(client_1, max_retries=3, base_backoff_sec=0.0)
            with pytest.raises(WireRetryExhaustedError):
                await mcp_1.invoke_tool(
                    "https://mcp.internal/invoke",
                    _sample_request("req-u"),
                    idempotency_key=None,
                )
        assert unkeyed_calls == 1

        calls_422 = 0

        def validation_422_handler(_req: httpx.Request) -> httpx.Response:
            nonlocal calls_422
            calls_422 += 1
            return httpx.Response(422, json={"detail": "unprocessable"})

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(validation_422_handler),
            timeout=build_strict_timeout(),
        ) as client_2:
            mcp_2 = ResilientMcpClient(client_2, max_retries=3, base_backoff_sec=0.0)
            with pytest.raises(NonRetryableWireError) as exc_info:
                await mcp_2.invoke_tool(
                    "https://mcp.internal/invoke",
                    _sample_request("req-422"),
                    idempotency_key="idem-422",
                )
            assert exc_info.value.status_code == 422
        assert calls_422 == 1

    asyncio.run(_scenario())


def test_rejects_mismatched_request_id_or_malformed_wire_response() -> None:
    async def _scenario() -> None:
        def bad_id_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "kind": "tool_success",
                    "request_id": "wrong-id",
                    "output_lines": [],
                    "duration_ms": 1,
                },
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(bad_id_handler),
            timeout=build_strict_timeout(),
        ) as http_client:
            mcp = ResilientMcpClient(http_client)
            with pytest.raises(WireContractError):
                await mcp.invoke_tool(
                    "https://mcp.internal/invoke",
                    _sample_request("req-expected"),
                    idempotency_key="idem-mismatch",
                )

    asyncio.run(_scenario())
