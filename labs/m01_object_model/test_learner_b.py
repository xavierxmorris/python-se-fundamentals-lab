"""Learner test suite for M01 Drill B (Spec-First AI Pair).

Spec-first tests for the remediated `RunContextBatcher`, written before the fix:
- No metadata state shared across `add_run` calls or batchers
- Caller `retries` and `metadata` are never mutated or aliased
- `RunContext.metadata` is read-only, so stored batch history cannot be corrupted
- `for_tenant` matches by value (`==`), not identity (`is`)
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from drill_b_ai_adapter import RunContextBatcher


def test_default_metadata_is_fresh_for_every_add_run() -> None:
    batcher = RunContextBatcher("wave-1")
    ctx_1 = batcher.add_run("task-1", "acme", [])
    ctx_2 = batcher.add_run("task-2", "acme", [])
    other = RunContextBatcher("wave-2").add_run("task-3", "acme", [])

    assert dict(ctx_1.metadata) == {"wave_id": "wave-1", "last_task_id": "task-1"}
    assert dict(ctx_2.metadata) == {"wave_id": "wave-1", "last_task_id": "task-2"}
    assert dict(other.metadata) == {"wave_id": "wave-2", "last_task_id": "task-3"}


@pytest.mark.parametrize(
    ("retries", "expected"),
    [([1, 2], (1, 2, 3)), ((1, 2), (1, 2, 3)), (range(1, 3), (1, 2, 3)), ([], (1,))],
    ids=["list", "tuple", "range", "empty-list"],
)
def test_add_run_appends_next_attempt_without_mutating_caller_retries(
    retries: Sequence[int], expected: tuple[int, ...]
) -> None:
    before = list(retries)

    ctx = RunContextBatcher("wave-1").add_run("task-1", "acme", retries)

    assert ctx.attempt_history == expected
    assert list(retries) == before


def test_run_context_metadata_is_a_read_only_private_copy() -> None:
    batcher = RunContextBatcher("wave-1")
    caller_meta = {"region": "au"}
    expected = {"region": "au", "wave_id": "wave-1", "last_task_id": "task-1"}

    ctx = batcher.add_run("task-1", "acme", [1], caller_meta)
    assert caller_meta == {"region": "au"}

    caller_meta["region"] = "mutated"
    with pytest.raises(TypeError):
        ctx.metadata["injected"] = "boom"  # type: ignore[index]
    with pytest.raises(TypeError):
        del ctx.metadata["region"]  # type: ignore[attr-defined]

    assert dict(ctx.metadata) == expected
    assert dict(batcher.snapshot_all()[0].metadata) == expected


def test_for_tenant_matches_by_value_in_insertion_order() -> None:
    batcher = RunContextBatcher("wave-1")
    tenant = "acme"
    built_at_runtime = "".join(["ac", "me"])
    assert built_at_runtime == tenant
    assert built_at_runtime is not tenant

    batcher.add_run("t-1", built_at_runtime, [])
    batcher.add_run("t-2", "globex", [])
    batcher.add_run("t-3", tenant, [])

    assert [ctx.task_id for ctx in batcher.for_tenant(tenant)] == ["t-1", "t-3"]
    assert batcher.for_tenant("missing") == []
