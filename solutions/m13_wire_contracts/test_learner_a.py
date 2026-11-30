"""Reference learner test suite for M13 Drill A (kills 100% of seeded_bugs_a mutants)."""

from __future__ import annotations

import asyncio
from typing import cast

import httpx
import pytest
from pydantic import ValidationError

from drill_a_core import (
    McpToolCallRequest,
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


def _req(request_id: str = "r-1") -> McpToolCallRequest:
    return McpToolCallRequest(
        request_id=request_id,
        tool_name="ledger.inspect",
        args=("--limit", "5"),
        metadata=ToolCallMetadata(tenant_id="acme", timeout_ms=800, dry_run=False, tags=("ro",)),
    )


def test_forbids_extra_keys_and_exports_additional_properties_false() -> None:
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_call","request_id":"r1","tool_name":"x",'
            '"metadata":{"tenant_id":"acme","timeout_ms":500,"hallucinated":1}}'
        )

    schema = export_strict_tool_schema()
    defs = cast(dict[str, object], schema.get("$defs", {}))
    assert defs
    for model_schema in defs.values():
        ms = cast(dict[str, object], model_schema)
        if ms.get("type") == "object" or "properties" in ms:
            assert ms.get("additionalProperties") is False


def test_strict_mode_rejects_string_booleans_and_numeric_strings() -> None:
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_call","request_id":"r1","tool_name":"x",'
            '"metadata":{"tenant_id":"acme","timeout_ms":500,"dry_run":"false"}}'
        )
    with pytest.raises(ValidationError):
        parse_wire_envelope(
            '{"kind":"tool_success","request_id":"r1","output_lines":[],"duration_ms":"15"}'
        )


def test_never_retries_unkeyed_post_or_422_errors() -> None:
    async def _scenario() -> None:
        unkeyed_hits = 0

        def unkeyed_handler(http_req: httpx.Request) -> httpx.Response:
            nonlocal unkeyed_hits
            unkeyed_hits += 1
            raise httpx.ReadTimeout("timeout", request=http_req)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(unkeyed_handler),
            timeout=build_strict_timeout(),
        ) as client_a:
            mcp_a = ResilientMcpClient(client_a, max_retries=2, base_backoff_sec=0.0)
            with pytest.raises(WireRetryExhaustedError):
                await mcp_a.invoke_tool("https://mcp.local/run", _req(), idempotency_key=None)
        assert unkeyed_hits == 1

        hits_422 = 0

        def handler_422(_http_req: httpx.Request) -> httpx.Response:
            nonlocal hits_422
            hits_422 += 1
            return httpx.Response(422)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler_422),
            timeout=build_strict_timeout(),
        ) as client_b:
            mcp_b = ResilientMcpClient(client_b, max_retries=2, base_backoff_sec=0.0)
            with pytest.raises(NonRetryableWireError):
                await mcp_b.invoke_tool("https://mcp.local/run", _req(), idempotency_key="k-1")
        assert hits_422 == 1

    asyncio.run(_scenario())


def test_enforces_four_phase_timeout_and_honors_retry_after_header() -> None:
    async def _scenario() -> None:
        async with httpx.AsyncClient(timeout=None) as bad_client:
            with pytest.raises(WireContractError):
                ResilientMcpClient(bad_client)

        sleeps: list[float] = []
        seq = 0

        async def capture_sleep(sec: float) -> None:
            sleeps.append(sec)

        def rate_limit_handler(_http_req: httpx.Request) -> httpx.Response:
            nonlocal seq
            seq += 1
            if seq == 1:
                return httpx.Response(429, headers={"Retry-After": "2.5"})
            return httpx.Response(
                200,
                json={
                    "kind": "tool_success",
                    "request_id": "r-1",
                    "output_lines": ["ok"],
                    "duration_ms": 9,
                },
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(rate_limit_handler),
            timeout=build_strict_timeout(),
        ) as ok_client:
            mcp = ResilientMcpClient(
                ok_client,
                max_retries=2,
                base_backoff_sec=0.05,
                sleep_fn=capture_sleep,
            )
            out = await mcp.invoke_tool("https://mcp.local/run", _req("r-1"), idempotency_key="k-9")
            assert isinstance(out, McpToolSuccess)
            assert sleeps == pytest.approx([2.5])

    asyncio.run(_scenario())
