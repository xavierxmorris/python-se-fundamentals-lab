"""Learner test suite for M01 Drill A (Cold-Turkey Core).

Extend this suite with unit and boundary tests covering:
- Deep aliasing isolation on caller input mutation (nested dicts/lists/sets)
- Deep aliasing isolation on mutating `spec.to_payload_dict()` return values
- Semantic equality (`==`) and `hash()` parity across dict key order & duplicate/reordered tags
- Immutability (attribute rebinding / new attribute assignment rejected) and `clone_with_overrides`
- Rejection of unfreezeable objects and invalid field types
"""

from __future__ import annotations

import pytest

from drill_a_core import TaskSpec, freeze_value


def test_freeze_value_turns_nested_lists_into_tuples() -> None:
    assert freeze_value([1, [2, 3]]) == (1, (2, 3))


@pytest.mark.parametrize("value", [None, True, 42, 3.5, "hello", b"data"])
def test_freeze_value_preserves_primitives(value: object) -> None:
    assert freeze_value(value) is value


def test_freeze_value_isolates_nested_containers_and_ignores_key_order() -> None:
    items = [1, 2]
    tags = {"a", "b"}
    raw = {"items": (items,), "meta": {"tags": tags}}
    frozen = freeze_value(raw)
    expected = freeze_value({"meta": {"tags": frozenset({"b", "a"})}, "items": [[1, 2]]})
    assert frozen == expected
    assert hash(frozen) == hash(expected)

    items.append(3)
    tags.add("c")
    raw.clear()

    assert frozen == expected
    assert hash(frozen) == hash(expected)


def test_freeze_value_keeps_mappings_distinct_from_sequences_and_sets() -> None:
    frozen = freeze_value({"a": 1})
    assert frozen != freeze_value((("a", 1),))
    assert frozen != freeze_value({("a", 1)})
    assert freeze_value({}) != freeze_value(())


@pytest.mark.parametrize(
    "value",
    [
        {"bad": bytearray(b"mutable")},
        {"bad": object()},
        {1: "non-string key"},
        [{"nested": {1: "non-string key"}}],
    ],
)
def test_freeze_value_rejects_unsupported_values_and_keys(value: object) -> None:
    with pytest.raises(TypeError):
        freeze_value(value)


def test_task_spec_exposes_validated_identity_fields() -> None:
    spec = TaskSpec("t-1", "acme", "search", {})
    assert (spec.task_id, spec.tenant, spec.tool_name) == ("t-1", "acme", "search")


@pytest.mark.parametrize(
    ("task_id", "tenant", "tool_name", "error"),
    [
        (123, "acme", "search", TypeError),
        ("t-1", None, "search", TypeError),
        ("t-1", "acme", b"search", TypeError),
        ("", "acme", "search", ValueError),
        ("t-1", "   ", "search", ValueError),
        ("t-1", "acme", "\t\n", ValueError),
    ],
)
def test_task_spec_rejects_invalid_identity_fields(
    task_id: object, tenant: object, tool_name: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        TaskSpec(task_id, tenant, tool_name, {})  # type: ignore[arg-type]
