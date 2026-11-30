"""M01 Drill B (Spec-First AI Pair): Flawed AI-generated RunContextBatcher.

Audit and fix the 3 object-model defects in this component:
1. Shared mutable default/class metadata dictionary across `add_run` calls.
2. In-place mutation of the caller's `retries` sequence (`retries.append(...)`).
3. Object identity comparison (`is`) instead of value equality (`==`) in `for_tenant`,
   plus exposed mutable `metadata` on `RunContext`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(slots=True, frozen=True)
class RunContext:
    """Execution context envelope attached to a scheduled TaskSpec."""

    task_id: str
    tenant: str
    attempt_history: tuple[int, ...]
    metadata: Mapping[str, str]


class RunContextBatcher:
    """Collects RunContext envelopes for a dispatch wave."""

    def __init__(self, wave_id: str) -> None:
        if not wave_id.strip():
            raise ValueError("wave_id must not be blank")
        self._wave_id = wave_id
        self._contexts: list[RunContext] = []

    @property
    def wave_id(self) -> str:
        return self._wave_id

    def add_run(
        self,
        task_id: str,
        tenant: str,
        retries: Sequence[int],
        metadata: Mapping[str, str] | None = None,
    ) -> RunContext:
        fresh_meta: dict[str, str] = {} if metadata is None else dict(metadata)
        fresh_meta.setdefault("wave_id", self._wave_id)
        fresh_meta["last_task_id"] = task_id

        attempts = (*retries, len(retries) + 1)

        ctx = RunContext(
            task_id=task_id,
            tenant=tenant,
            attempt_history=attempts,
            # MappingProxyType is a read-only view, not a copy: wrap only our private dict.
            metadata=MappingProxyType(fresh_meta),
        )
        self._contexts.append(ctx)
        return ctx

    def for_tenant(self, tenant: str) -> list[RunContext]:
        return [ctx for ctx in self._contexts if ctx.tenant == tenant]

    def snapshot_all(self) -> tuple[RunContext, ...]:
        return tuple(self._contexts)
