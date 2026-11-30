"""M01 Drill A (Cold-Turkey Core, AI OFF): Object Model, Aliasing, Identity & Hashing.

Behavioral Contract
-------------------
1. `freeze_value(value: object) -> Hashable`:
   - Primitives (`None`, `bool`, `int`, `float`, `str`, `bytes`) -> unchanged.
   - `list` or `tuple` -> `tuple` of recursively frozen items.
   - `set` or `frozenset` -> `frozenset` of recursively frozen items.
   - `Mapping` -> validate every key is `str` (else `TypeError`), recursively freeze values,
     and return an immutable, hashable representation invariant to key insertion order.
   - Any other type (`bytearray`, `object()`, custom mutable instances) -> raise `TypeError`.

2. `TaskSpec`:
   - Must use `__slots__` (no per-instance `__dict__`; dynamic attribute assignment raises `AttributeError`).
   - `__init__(self, task_id: str, tenant: str, tool_name: str, payload: Mapping[str, object], tags: Iterable[str] = ())`
   - Validate `task_id`, `tenant`, `tool_name` are `str` (`TypeError` otherwise) and non-blank (`ValueError` if `.strip() == ""`).
   - Validate `payload` is a `Mapping` with `str` keys and freeze/deep-copy its contents defensively.
   - Normalize `tags` into a sorted, deduplicated `tuple[str, ...]` (`TypeError` if `tags` is a bare `str`/`bytes` or any element is not `str` — note: accept any `Iterable[str]` such as `list[str]`, `tuple[str, ...]`, `set[str]`; reject non-`str` elements with `TypeError`).
   - Read-only properties: `task_id`, `tenant`, `tool_name`, `tags`.
   - `to_payload_dict(self) -> dict[str, object]`: return a fresh deep copy (`dict` / `list` / `set`) so mutating the returned dict/lists never mutates `self`.
   - Semantic `__eq__` and `__hash__`: equal content (regardless of original dict key order or duplicate/unsorted input tags) yields `a == b` and `hash(a) == hash(b)`.

3. `clone_with_overrides(spec: TaskSpec, *, task_id=None, tenant=None, tool_name=None, payload=None, tags=None) -> TaskSpec`:
   - Return a new `TaskSpec` with specified fields overridden, leaving `spec` untouched and isolated.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass
from typing import TypeIs


@dataclass(slots=True, frozen=True)
class _FrozenMapping:
    """Hashable, order-independent canonical mapping representation."""

    entries: tuple[tuple[str, Hashable], ...]


def _is_list_or_tuple(value: object) -> TypeIs[list[object] | tuple[object, ...]]:
    return isinstance(value, (list, tuple))


def _is_set_or_frozenset(value: object) -> TypeIs[set[object] | frozenset[object]]:
    return isinstance(value, (set, frozenset))


def _is_mapping(value: object) -> TypeIs[Mapping[object, object]]:
    return isinstance(value, Mapping)


def _is_iterable(value: object) -> TypeIs[Iterable[object]]:
    return isinstance(value, Iterable)


def freeze_value(value: object) -> Hashable:
    """Recursively convert nested containers into an immutable, hashable value."""
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if _is_list_or_tuple(value):
        return tuple(freeze_value(item) for item in value)
    if _is_set_or_frozenset(value):
        return frozenset(freeze_value(item) for item in value)
    if _is_mapping(value):
        pairs: list[tuple[str, Hashable]] = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"mapping keys must be str, got {type(key).__name__}")
            pairs.append((key, freeze_value(item)))
        pairs.sort(key=lambda pair: pair[0])
        return _FrozenMapping(tuple(pairs))
    raise TypeError(f"Unsupported value type for freeze_value: {type(value).__name__}")


def _validate_non_blank_str(name: str, value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a str, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{name} must not be empty or whitespace")
    return value


def _normalize_tags(tags: object) -> tuple[str, ...]:
    if isinstance(tags, (str, bytes)) or not _is_iterable(tags):
        raise TypeError("tags must be an iterable of str, not a bare str/bytes")
    unique: set[str] = set()
    for tag in tags:
        if not isinstance(tag, str):
            raise TypeError(f"every tag must be a str, got {type(tag).__name__}")
        unique.add(tag)
    return tuple(sorted(unique))


def _deep_clone_mapping(mapping: object) -> dict[str, object]:
    if not _is_mapping(mapping):
        raise TypeError(f"payload must be a Mapping, got {type(mapping).__name__}")
    clone: dict[str, object] = {}
    for key, item in mapping.items():
        if not isinstance(key, str):
            raise TypeError(f"mapping keys must be str, got {type(key).__name__}")
        clone[key] = _deep_clone_value(item)
    return clone


def _deep_clone_value(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if _is_list_or_tuple(value):
        return [_deep_clone_value(item) for item in value]
    if _is_set_or_frozenset(value):
        # Set members must stay hashable, so copy each one as its frozen form.
        return {freeze_value(item) for item in value}
    if _is_mapping(value):
        return _deep_clone_mapping(value)
    raise TypeError(f"Unsupported payload value type: {type(value).__name__}")


class TaskSpec:
    """Immutable, hashable, aliasing-safe specification for a TaskLedger job."""

    __slots__ = ("_frozen_payload", "_payload_template", "_tags", "_task_id", "_tenant", "_tool_name")

    _task_id: str
    _tenant: str
    _tool_name: str
    _payload_template: dict[str, object]
    _tags: tuple[str, ...]
    _frozen_payload: Hashable

    def __init__(
        self,
        task_id: str,
        tenant: str,
        tool_name: str,
        payload: Mapping[str, object],
        tags: Iterable[str] = (),
    ) -> None:
        valid_task_id = _validate_non_blank_str("task_id", task_id)
        valid_tenant = _validate_non_blank_str("tenant", tenant)
        valid_tool_name = _validate_non_blank_str("tool_name", tool_name)
        payload_copy = _deep_clone_mapping(payload)
        normalized_tags = _normalize_tags(tags)

        # __setattr__ is blocked below, so the constructor writes slots via object's own setter.
        object.__setattr__(self, "_task_id", valid_task_id)
        object.__setattr__(self, "_tenant", valid_tenant)
        object.__setattr__(self, "_tool_name", valid_tool_name)
        object.__setattr__(self, "_payload_template", payload_copy)
        object.__setattr__(self, "_tags", normalized_tags)
        object.__setattr__(self, "_frozen_payload", freeze_value(payload_copy))

    def _value_key(self) -> tuple[object, ...]:
        # One key drives both __eq__ and __hash__, so equal specs always hash equally.
        return (self._task_id, self._tenant, self._tool_name, self._frozen_payload, self._tags)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, TaskSpec):
            return NotImplemented
        return self._value_key() == other._value_key()

    def __hash__(self) -> int:
        return hash(self._value_key())

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"TaskSpec is immutable; cannot set {name!r}")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"TaskSpec is immutable; cannot delete {name!r}")

    def __reduce__(self) -> tuple[type[TaskSpec], tuple[object, ...]]:
        # copy/deepcopy/pickle would otherwise restore slots via the blocked __setattr__.
        fields = (self._task_id, self._tenant, self._tool_name, self.to_payload_dict(), self._tags)
        return (type(self), fields)

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def tenant(self) -> str:
        return self._tenant

    @property
    def tool_name(self) -> str:
        return self._tool_name

    @property
    def tags(self) -> tuple[str, ...]:
        return self._tags

    def to_payload_dict(self) -> dict[str, object]:
        """Return a fresh deep mutable dictionary copy of the payload."""
        return _deep_clone_mapping(self._payload_template)


def clone_with_overrides(
    spec: TaskSpec,
    *,
    task_id: str | None = None,
    tenant: str | None = None,
    tool_name: str | None = None,
    payload: Mapping[str, object] | None = None,
    tags: Iterable[str] | None = None,
) -> TaskSpec:
    """Create an isolated copy of `spec` with any non-None fields replaced."""
    # `is None`, not truthiness: an explicit {} payload or () tags is a real override.
    # Building through TaskSpec(...) re-runs validation, deep-copying and tag normalization.
    return TaskSpec(
        spec.task_id if task_id is None else task_id,
        spec.tenant if tenant is None else tenant,
        spec.tool_name if tool_name is None else tool_name,
        spec.to_payload_dict() if payload is None else payload,
        spec.tags if tags is None else tags,
    )
