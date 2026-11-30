"""Gate 5 runtime invariant check for M13 Wire Contracts (`Pydantic v2` + `httpx`)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import cast

import httpx


def _verify_additional_props_false(node: object) -> tuple[int, str | None]:
    count = 0
    if isinstance(node, dict):
        d = cast(dict[str, object], node)
        if d.get("type") == "object" or "properties" in d:
            count += 1
            if d.get("additionalProperties") is not False:
                return count, f"schema object missing additionalProperties=False: {d.get('title')!r}"
        for val in d.values():
            sub_count, err = _verify_additional_props_false(val)
            count += sub_count
            if err is not None:
                return count, err
    elif isinstance(node, list):
        for item in cast(list[object], node):
            sub_count, err = _verify_additional_props_false(item)
            count += sub_count
            if err is not None:
                return count, err
    return count, None


def run_check(module_dir: Path) -> tuple[bool, str]:
    if not (module_dir / "drill_a_core.py").is_file():
        return False, "missing drill_a_core.py"

    try:
        import drill_a_core
    except Exception as exc:
        return False, f"failed to import drill_a_core: {exc}"

    # 1. Verify model_config flags across all Pydantic wire models
    models = (
        drill_a_core.ToolCallMetadata,
        drill_a_core.McpToolCallRequest,
        drill_a_core.McpToolSuccess,
        drill_a_core.McpToolFailure,
    )
    for model_cls in models:
        cfg = model_cls.model_config
        if cfg.get("strict") is not True:
            return False, f"{model_cls.__name__} missing strict=True in model_config"
        if cfg.get("extra") != "forbid":
            return False, f"{model_cls.__name__} missing extra='forbid' in model_config"
        if cfg.get("frozen") is not True:
            return False, f"{model_cls.__name__} missing frozen=True in model_config"

    # 2. Verify recursive strict JSON schema generation
    try:
        schema = drill_a_core.export_strict_tool_schema()
    except Exception as exc:
        return False, f"export_strict_tool_schema() failed: {exc}"

    obj_count, schema_err = _verify_additional_props_false(schema)
    if schema_err is not None:
        return False, schema_err
    if obj_count < 4:
        return False, f"expected >=4 strict object schemas, found {obj_count}"

    # 3. Run offline MockTransport fault-injection matrix
    async def _fault_matrix() -> tuple[bool, str]:
        req = drill_a_core.McpToolCallRequest(
            request_id="g5-req",
            tool_name="ledger.compact",
            args=("--dry-run",),
            metadata=drill_a_core.ToolCallMetadata(
                tenant_id="acme",
                timeout_ms=1000,
                dry_run=True,
                tags=("gate5",),
            ),
        )
        attempts = [0]
        sleeps: list[float] = []

        async def track_sleep(sec: float) -> None:
            sleeps.append(sec)

        def fault_handler(http_req: httpx.Request) -> httpx.Response:
            attempts[0] += 1
            if attempts[0] == 1:
                raise httpx.ConnectTimeout("connect timeout", request=http_req)
            if attempts[0] == 2:
                return httpx.Response(429, headers={"Retry-After": "0.75"})
            return httpx.Response(
                200,
                json={
                    "kind": "tool_failure",
                    "request_id": "g5-req",
                    "error_code": "LOCK_BUSY",
                    "retryable": True,
                },
            )

        timeout = drill_a_core.build_strict_timeout(connect=1.0, read=2.0, write=2.0, pool=1.0)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(fault_handler),
            timeout=timeout,
        ) as client:
            mcp = drill_a_core.ResilientMcpClient(
                client,
                max_retries=2,
                base_backoff_sec=0.05,
                sleep_fn=track_sleep,
            )
            outcome = await mcp.invoke_tool(
                "https://mcp.internal/tools",
                req,
                idempotency_key="g5-idem-1",
            )
            if not isinstance(outcome, drill_a_core.McpToolFailure):
                return False, f"unexpected outcome type: {type(outcome)!r}"
            if attempts[0] != 3 or len(sleeps) != 2 or abs(sleeps[1] - 0.75) > 1e-6:
                return False, f"unexpected retry trace: attempts={attempts[0]}, sleeps={sleeps}"

        return (
            True,
            f"verified {obj_count} strict JSON Schema objects (additionalProperties=False) "
            "and offline MockTransport fault matrix",
        )

    try:
        return asyncio.run(_fault_matrix())
    except Exception as exc:
        return False, f"offline fault-injection matrix failed: {exc}"
