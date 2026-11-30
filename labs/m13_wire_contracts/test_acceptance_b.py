"""Frozen acceptance suite for M13 Drill B (`LegacyWebhookBridge`)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import cast

import httpx
import pytest
from pydantic import ValidationError

from drill_a_core import NonRetryableWireError
from drill_b_ai_adapter import LegacyWebhookBridge, parse_webhook_event


class _LifecycleTrackingTransport(httpx.AsyncBaseTransport):
    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self._inner = httpx.MockTransport(handler)
        self.closed = False
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        self.closed = True
        await self._inner.aclose()


def test_webhook_event_enforces_strict_types_forbids_extras_and_deep_immutability() -> None:
    ev = parse_webhook_event(
        '{"event_id":"evt-1","tenant_id":"acme","livemode":true,"tags":["billing","prod"]}'
    )
    assert ev.tags == ("billing", "prod")
    assert isinstance(ev.tags, tuple)

    # Extra unknown field must fail validation
    with pytest.raises(ValidationError):
        parse_webhook_event(
            '{"event_id":"evt-1","tenant_id":"acme","livemode":false,"unexpected":"boom"}'
        )

    # Lax string `"false"` must fail strict validation
    with pytest.raises(ValidationError):
        parse_webhook_event('{"event_id":"evt-1","tenant_id":"acme","livemode":"false"}')


def test_forward_webhook_closes_transport_and_fails_fast_on_422() -> None:
    async def _scenario() -> None:
        sleeps: list[float] = []

        async def record_sleep(delay: float) -> None:
            sleeps.append(delay)

        bridge = LegacyWebhookBridge(max_retries=2, base_backoff_sec=0.01, sleep_fn=record_sleep)

        # Case 1: Transient 503 then 202 succeeds and closes AsyncClient transport
        seq = 0

        def transient_handler(req: httpx.Request) -> httpx.Response:
            nonlocal seq
            seq += 1
            ext = req.extensions.get("timeout", {})
            assert isinstance(ext, dict)
            timeout_map = cast(dict[str, object], ext)
            assert all(timeout_map.get(k) is not None for k in ("connect", "read", "write", "pool"))
            if seq == 1:
                return httpx.Response(503)
            return httpx.Response(202, json={"accepted": True})

        t_ok = _LifecycleTrackingTransport(transient_handler)
        ev = await bridge.forward_webhook(
            "https://hooks.internal/events",
            '{"event_id":"evt-9","tenant_id":"acme","livemode":false,"tags":["sync"]}',
            idempotency_key="wh-key-9",
            transport=t_ok,
        )
        assert ev.event_id == "evt-9"
        assert len(t_ok.requests) == 2
        assert t_ok.closed is True

        # Case 2: HTTP 422 fails fast on attempt 1 AND still closes AsyncClient transport
        t_422 = _LifecycleTrackingTransport(lambda _req: httpx.Response(422))
        with pytest.raises(NonRetryableWireError) as exc_info:
            await bridge.forward_webhook(
                "https://hooks.internal/events",
                '{"event_id":"evt-422","tenant_id":"acme","livemode":false}',
                idempotency_key="wh-key-422",
                transport=t_422,
            )
        assert exc_info.value.status_code == 422
        assert len(t_422.requests) == 1
        assert t_422.closed is True

    asyncio.run(_scenario())
