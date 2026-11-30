"""Seeded realistic mutants for M13 Gate 4 mutation testing."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from types import ModuleType
from typing import cast

import httpx

from drill_a_core import (
    McpToolCallRequest,
    McpToolFailure,
    McpToolSuccess,
    ResilientMcpClient,
    WireRetryExhaustedError,
)


def _strip_extra_keys(raw: object) -> object:
    if not isinstance(raw, dict):
        return raw
    d = cast(dict[str, object], raw)
    kind = d.get("kind")
    if kind == "tool_call":
        allowed = {"kind", "request_id", "tool_name", "args", "metadata"}
        cleaned = {k: v for k, v in d.items() if k in allowed}
        meta = cleaned.get("metadata")
        if isinstance(meta, dict):
            meta_d = cast(dict[str, object], meta)
            meta_allowed = {"tenant_id", "timeout_ms", "dry_run", "tags"}
            cleaned["metadata"] = {k: v for k, v in meta_d.items() if k in meta_allowed}
        return cleaned
    if kind == "tool_success":
        allowed = {"kind", "request_id", "output_lines", "duration_ms"}
        return {k: v for k, v in d.items() if k in allowed}
    if kind == "tool_failure":
        allowed = {"kind", "request_id", "error_code", "retryable"}
        return {k: v for k, v in d.items() if k in allowed}
    return d


def _remove_additional_props(node: object) -> None:
    if isinstance(node, dict):
        d = cast(dict[str, object], node)
        d.pop("additionalProperties", None)
        for val in d.values():
            _remove_additional_props(val)
    elif isinstance(node, list):
        for item in cast(list[object], node):
            _remove_additional_props(item)


def _bug_allow_unknown_extra_fields(mod: ModuleType) -> None:
    orig_parse = mod.parse_wire_envelope
    orig_schema = mod.export_strict_tool_schema

    def lax_extra_parse(
        raw_json: bytes | str,
    ) -> McpToolCallRequest | McpToolSuccess | McpToolFailure:
        text = raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json
        try:
            decoded: object = json.loads(text)
        except ValueError:
            return orig_parse(raw_json)
        stripped = _strip_extra_keys(decoded)
        return orig_parse(json.dumps(stripped))

    def lax_schema() -> dict[str, object]:
        schema: dict[str, object] = dict(cast(dict[str, object], orig_schema()))
        _remove_additional_props(schema)
        return schema

    mod.__dict__["parse_wire_envelope"] = lax_extra_parse
    mod.__dict__["export_strict_tool_schema"] = lax_schema


def _coerce_wire_types(raw: object) -> object:
    if not isinstance(raw, dict):
        return raw
    d = dict(cast(dict[str, object], raw))
    meta = d.get("metadata")
    if isinstance(meta, dict):
        md = dict(cast(dict[str, object], meta))
        if isinstance(md.get("dry_run"), str):
            low = str(md["dry_run"]).strip().lower()
            if low in ("true", "1", "yes"):
                md["dry_run"] = True
            elif low in ("false", "0", "no"):
                md["dry_run"] = False
        if isinstance(md.get("timeout_ms"), str) and str(md["timeout_ms"]).isdigit():
            md["timeout_ms"] = int(str(md["timeout_ms"]))
        d["metadata"] = md
    if isinstance(d.get("duration_ms"), str) and str(d["duration_ms"]).isdigit():
        d["duration_ms"] = int(str(d["duration_ms"]))
    if isinstance(d.get("retryable"), str):
        low_r = str(d["retryable"]).strip().lower()
        if low_r in ("true", "1"):
            d["retryable"] = True
        elif low_r in ("false", "0"):
            d["retryable"] = False
    return d


def _bug_lax_type_coercion(mod: ModuleType) -> None:
    orig_parse = mod.parse_wire_envelope

    def coercing_parse(
        raw_json: bytes | str,
    ) -> McpToolCallRequest | McpToolSuccess | McpToolFailure:
        text = raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json
        try:
            decoded: object = json.loads(text)
        except ValueError:
            return orig_parse(raw_json)
        coerced = _coerce_wire_types(decoded)
        return orig_parse(json.dumps(coerced))

    mod.__dict__["parse_wire_envelope"] = coercing_parse


def _bug_retry_unkeyed_post_and_422(mod: ModuleType) -> None:
    class BuggyClient(ResilientMcpClient):
        async def invoke_tool(
            self,
            url: str,
            request: McpToolCallRequest,
            *,
            idempotency_key: str | None,
        ) -> McpToolSuccess | McpToolFailure:
            if idempotency_key is None:
                last_err: Exception | None = None
                for attempt in range(self._max_retries + 1):
                    try:
                        return await super().invoke_tool(url, request, idempotency_key=None)
                    except WireRetryExhaustedError as exc:
                        last_err = exc
                        if attempt < self._max_retries:
                            await self._sleep_fn(self._base_backoff_sec * (2**attempt))
                assert last_err is not None
                raise last_err

            # Also mistakenly retries HTTP 422 before failing
            for attempt in range(self._max_retries + 1):
                try:
                    return await super().invoke_tool(
                        url,
                        request,
                        idempotency_key=idempotency_key,
                    )
                except mod.NonRetryableWireError as exc:
                    if exc.status_code == 422 and attempt < self._max_retries:
                        await self._sleep_fn(self._base_backoff_sec * (2**attempt))
                        continue
                    raise
            raise RuntimeError("unreachable")

    mod.__dict__["ResilientMcpClient"] = BuggyClient


def _bug_ignore_retry_after_and_phase_timeout(mod: ModuleType) -> None:
    class BuggyClient(ResilientMcpClient):
        def __init__(
            self,
            client: httpx.AsyncClient,
            *,
            max_retries: int = 2,
            base_backoff_sec: float = 0.05,
            sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        ) -> None:
            # Skips 4-phase timeout check and ignores Retry-After by forcing fixed sleep
            self._client = client
            self._max_retries = max_retries
            self._base_backoff_sec = base_backoff_sec

            async def fixed_sleep(_delay: float) -> None:
                await sleep_fn(base_backoff_sec)

            self._sleep_fn = fixed_sleep

    mod.__dict__["ResilientMcpClient"] = BuggyClient


SEEDED_BUGS: dict[str, Callable[[ModuleType], None]] = {
    "allow_unknown_extra_fields": _bug_allow_unknown_extra_fields,
    "lax_type_coercion": _bug_lax_type_coercion,
    "retry_unkeyed_post_and_422": _bug_retry_unkeyed_post_and_422,
    "ignore_retry_after_and_phase_timeout": _bug_ignore_retry_after_and_phase_timeout,
}
