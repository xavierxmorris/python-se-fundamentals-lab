"""Learner test suite for M01 Drill A (Cold-Turkey Core).

Extend this suite with unit and boundary tests covering:
- Deep aliasing isolation on caller input mutation (nested dicts/lists/sets)
- Deep aliasing isolation on mutating `spec.to_payload_dict()` return values
- Semantic equality (`==`) and `hash()` parity across dict key order & duplicate/reordered tags
- Immutability (attribute rebinding / new attribute assignment rejected) and `clone_with_overrides`
- Rejection of unfreezeable objects and invalid field types
"""

from __future__ import annotations

import copy
import pickle
from collections.abc import Callable, Iterable
from unittest.mock import ANY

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


def test_task_spec_is_isolated_from_later_caller_mutations() -> None:
    items = [1, 2]
    retries = [1]
    labels = {"a"}
    payload: dict[str, object] = {"items": items, "meta": {"retries": retries}, "labels": labels}
    raw_tags = ["urgent"]
    spec = TaskSpec("t-1", "acme", "search", payload, raw_tags)

    items.append(99)
    retries.append(99)
    labels.add("injected")
    payload["late"] = True
    raw_tags.append("injected")

    assert spec.to_payload_dict() == {"items": [1, 2], "meta": {"retries": [1]}, "labels": {"a"}}
    assert spec.tags == ("urgent",)


def test_to_payload_dict_returns_a_fresh_deep_copy_on_every_call() -> None:
    spec = TaskSpec("t-1", "acme", "search", {"items": [1, 2], "meta": {"k": "v"}, "pair": (1, 2)})

    first = spec.to_payload_dict()
    second = spec.to_payload_dict()

    assert first == second == {"items": [1, 2], "meta": {"k": "v"}, "pair": [1, 2]}
    assert first is not second
    assert first["items"] is not second["items"]
    assert first["meta"] is not second["meta"]


def test_to_payload_dict_keeps_set_members_hashable() -> None:
    spec = TaskSpec("t-1", "acme", "search", {"coords": {(1, 2)}})
    assert spec.to_payload_dict() == {"coords": {(1, 2)}}


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (["b", "a", "a"], ("a", "b")),
        ({"z", "y"}, ("y", "z")),
        (("solo",), ("solo",)),
        ((), ()),
    ],
)
def test_task_spec_normalizes_tags_to_sorted_unique_tuple(
    tags: Iterable[str], expected: tuple[str, ...]
) -> None:
    assert TaskSpec("t-1", "acme", "search", {}, tags).tags == expected


@pytest.mark.parametrize("tags", ["urgent", b"urgent", [123], ["ok", None], 42])
def test_task_spec_rejects_invalid_tags(tags: object) -> None:
    with pytest.raises(TypeError):
        TaskSpec("t-1", "acme", "search", {}, tags)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "payload",
    [["not", "a", "mapping"], None, {1: "int-key"}, {"bad": bytearray(b"x")}, {"s": {object()}}],
)
def test_task_spec_rejects_invalid_payload(payload: object) -> None:
    with pytest.raises(TypeError):
        TaskSpec("t-1", "acme", "search", payload)  # type: ignore[arg-type]


def _snapshot(spec: TaskSpec) -> tuple[object, ...]:
    return (spec.task_id, spec.tenant, spec.tool_name, spec.to_payload_dict(), spec.tags)


@pytest.mark.parametrize(
    "name",
    ["tenant", "extra", "_task_id", "_tenant", "_tool_name", "_payload_template", "_tags"],
)
def test_task_spec_rejects_setting_and_deleting_any_attribute(name: str) -> None:
    spec = TaskSpec("t-1", "acme", "search", {"items": [1]}, ["a"])
    before = _snapshot(spec)

    with pytest.raises(AttributeError):
        setattr(spec, name, "evil")
    with pytest.raises(AttributeError):
        delattr(spec, name)

    assert _snapshot(spec) == before
    assert not hasattr(spec, "__dict__")


def _pickle_round_trip(spec: TaskSpec) -> TaskSpec:
    restored: TaskSpec = pickle.loads(pickle.dumps(spec))
    return restored


@pytest.mark.parametrize(
    "duplicate",
    [copy.copy, copy.deepcopy, _pickle_round_trip],
    ids=["copy", "deepcopy", "pickle"],
)
def test_task_spec_survives_copy_and_pickle(duplicate: Callable[[TaskSpec], TaskSpec]) -> None:
    spec = TaskSpec("t-1", "acme", "search", {"items": [1], "s": {(1, 2)}}, ["b", "a"])
    assert _snapshot(duplicate(spec)) == _snapshot(spec)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            ({"z": [1, {"y": 2, "x": 1}], "a": {"k2": "v2", "k1": "v1"}}, ["a"]),
            ({"a": {"k1": "v1", "k2": "v2"}, "z": [1, {"x": 1, "y": 2}]}, ["a"]),
        ),
        (({"x": 1}, ["b", "a", "a"]), ({"x": 1}, ["a", "b"])),
    ],
    ids=["payload-key-order", "tag-order-and-duplicates"],
)
def test_equal_content_gives_equal_specs_with_equal_hashes(
    first: tuple[dict[str, object], list[str]], second: tuple[dict[str, object], list[str]]
) -> None:
    spec_a = TaskSpec("t-1", "acme", "index", *first)
    spec_b = TaskSpec("t-1", "acme", "index", *second)

    assert spec_a == spec_b
    assert hash(spec_a) == hash(spec_b)
    assert len({spec_a, spec_b}) == 1
    assert {spec_a: "cached"}[spec_b] == "cached"


@pytest.mark.parametrize(
    "other",
    [
        TaskSpec("t-2", "acme", "index", {"x": [1]}, ["a"]),
        TaskSpec("t-1", "globex", "index", {"x": [1]}, ["a"]),
        TaskSpec("t-1", "acme", "search", {"x": [1]}, ["a"]),
        TaskSpec("t-1", "acme", "index", {"x": [2]}, ["a"]),
        TaskSpec("t-1", "acme", "index", {"x": [1], "y": None}, ["a"]),
        TaskSpec("t-1", "acme", "index", {"x": [1]}, ["b"]),
    ],
    ids=["task_id", "tenant", "tool_name", "payload-value", "payload-extra-key", "tags"],
)
def test_specs_differing_in_any_field_are_not_equal(other: TaskSpec) -> None:
    assert TaskSpec("t-1", "acme", "index", {"x": [1]}, ["a"]) != other


def test_task_spec_equality_defers_to_other_types() -> None:
    spec = TaskSpec("t-1", "acme", "index", {})
    assert spec != ("t-1", "acme", "index", {}, ())
    # Returning NotImplemented (not False) lets the other operand decide, e.g. mock.ANY.
    assert spec == ANY
