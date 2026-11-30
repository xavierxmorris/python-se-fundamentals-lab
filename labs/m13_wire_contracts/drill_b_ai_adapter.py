"""M13 Drill B (Spec-First AI Pair): LegacyWebhookBridge.

WARNING: This AI-generated Pydantic + HTTPX webhook forwarder contains 4 classic defects:
  1. `WebhookEvent` omits `strict=True` and `extra="forbid"`, silently dropping unknown keys
     and coercing strings like `"false"` into booleans.
  2. `WebhookEvent` stores a mutable `list[str]` on a `frozen=True` `BaseModel`, allowing
     callers to mutate `event.tags.append(...)` in place.
  3. `LegacyWebhookBridge.forward_webhook` instantiates `httpx.AsyncClient` without `async with`
     or 4-phase timeouts, leaking unclosed transports when requests succeed or raise.
  4. `LegacyWebhookBridge.forward_webhook` blindly retries `HTTP 422` client errors instead of
     failing fast with `NonRetryableWireError`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field

from drill_a_core import NonRetryableWireError, WireRetryExhaustedError


class WebhookEvent(BaseModel):
    """Inbound webhook payload forwarded to downstream TaskLedger sinks."""

    model_config = ConfigDict(frozen=True)

    event_id: Annotated[str, Field(min_length=1)]
    tenant_id: Annotated[str, Field(min_length=1)]
    livemode: bool = False
    tags: list[str] = Field(default_factory=list)


def parse_webhook_event(raw_json: bytes | str) -> WebhookEvent:
    """Validate raw webhook JSON into a frozen `WebhookEvent`."""
    return WebhookEvent.model_validate_json(raw_json)


class LegacyWebhookBridge:
    """Forwards validated webhook events over HTTPX with bounded transient retries."""

    def __init__(
        self,
        *,
        max_retries: int = 2,
        base_backoff_sec: float = 0.02,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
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
        client = httpx.AsyncClient(transport=transport, timeout=None)

        for attempt in range(self._max_retries + 1):
            resp = await client.post(
                url,
                content=event.model_dump_json().encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Idempotency-Key": idempotency_key,
                },
            )
            if resp.status_code in (200, 202):
                return event
            if resp.status_code in (422, 502, 503, 504) and attempt < self._max_retries:
                await self._sleep_fn(self._base_backoff_sec * (2**attempt))
                continue
            if 400 <= resp.status_code < 500 and resp.status_code != 429:
                raise NonRetryableWireError(resp.status_code)
            break

        raise WireRetryExhaustedError("webhook delivery retries exhausted")
