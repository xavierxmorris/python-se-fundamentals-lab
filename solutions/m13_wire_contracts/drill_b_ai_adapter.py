"""Reference solution for M13 Drill B: Hardened `LegacyWebhookBridge`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field

from drill_a_core import NonRetryableWireError, WireRetryExhaustedError, build_strict_timeout


class WebhookEvent(BaseModel):
    """Strict, deeply immutable inbound webhook payload."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    event_id: Annotated[str, Field(min_length=1)]
    tenant_id: Annotated[str, Field(min_length=1)]
    livemode: bool = False
    tags: tuple[str, ...] = ()


def parse_webhook_event(raw_json: bytes | str) -> WebhookEvent:
    """Validate raw webhook JSON strictly into a frozen `WebhookEvent`."""
    return WebhookEvent.model_validate_json(raw_json, strict=True)


class LegacyWebhookBridge:
    """Forwards validated webhook events over HTTPX with strict lifecycle & retry discipline."""

    def __init__(
        self,
        *,
        max_retries: int = 2,
        base_backoff_sec: float = 0.02,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if isinstance(max_retries, bool) or max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self._max_retries = max_retries
        self._base_backoff_sec = base_backoff_sec
        self._sleep_fn = sleep_fn

    async def forward_webhook(
        self,
        url: str,
        raw_event_json: bytes | str,
        *,
        idempotency_key: str,
        transport: httpx.AsyncBaseTransport,
    ) -> WebhookEvent:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key must be non-empty")

        event = parse_webhook_event(raw_event_json)
        payload_bytes = event.model_dump_json().encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        }

        async with httpx.AsyncClient(
            transport=transport,
            timeout=build_strict_timeout(),
        ) as client:
            for attempt in range(self._max_retries + 1):
                delay = self._base_backoff_sec * (2**attempt)
                try:
                    resp = await client.post(url, content=payload_bytes, headers=headers)
                except (httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
                    if attempt < self._max_retries:
                        await self._sleep_fn(delay)
                        continue
                    raise WireRetryExhaustedError("webhook transport retries exhausted") from exc

                if resp.status_code in (200, 202):
                    return event
                if resp.status_code in (429, 502, 503, 504):
                    if attempt < self._max_retries:
                        await self._sleep_fn(delay)
                        continue
                    raise WireRetryExhaustedError(
                        f"webhook transient HTTP {resp.status_code} retries exhausted"
                    )
                if 400 <= resp.status_code < 500:
                    raise NonRetryableWireError(resp.status_code)
                raise WireRetryExhaustedError(f"unexpected webhook HTTP {resp.status_code}")

        raise WireRetryExhaustedError("webhook delivery retries exhausted")
