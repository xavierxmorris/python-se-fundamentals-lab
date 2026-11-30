"""Seeded realistic mutants for M14 Gate 4 mutation testing."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from types import ModuleType

from drill_a_core import (
    DEFAULT_GLOBAL_TRIGGERS,
    ArchViolation,
    EmptyTestSliceError,
    LayerRule,
)


def _bug_ignore_relative_imports(mod: ModuleType) -> None:
    orig_check = mod.check_architecture_rules

    def blind_relative_check(
        source_tree: Mapping[str, str],
        layer_rules: Sequence[LayerRule],
    ) -> list[ArchViolation]:
        sanitized: dict[str, str] = {}
        for path, src in source_tree.items():
            # Replaces `from .foo import bar` / `from ..infra import db` with `pass`
            cleaned_lines = [
                "pass" if re.match(r"^\s*from\s+\.+", ln) else ln
                for ln in src.splitlines()
            ]
            sanitized[path] = "\n".join(cleaned_lines)
        return list(orig_check(sanitized, layer_rules))

    mod.__dict__["check_architecture_rules"] = blind_relative_check


def _bug_direct_one_hop_reverse_only(mod: ModuleType) -> None:
    def one_hop_select(
        import_graph: Mapping[str, AbstractSet[str]],
        changed_files: Iterable[str],
        all_tests: AbstractSet[str],
        global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS,
    ) -> tuple[str, ...]:
        norm_tests = {t.replace("\\", "/").lstrip("./") for t in all_tests}
        norm_changed = [c.replace("\\", "/").lstrip("./") for c in changed_files]
        norm_triggers = {g.replace("\\", "/").lstrip("./") for g in global_triggers}
        if not norm_changed:
            raise EmptyTestSliceError("no changed files")
        if any(c in norm_triggers or c.endswith("/conftest.py") for c in norm_changed):
            if not norm_tests:
                raise EmptyTestSliceError("empty all_tests")
            return tuple(sorted(norm_tests))

        changed_set = set(norm_changed)
        direct: set[str] = {c for c in changed_set if c in norm_tests}
        for importer, deps in import_graph.items():
            norm_imp = importer.replace("\\", "/").lstrip("./")
            norm_deps = {d.replace("\\", "/").lstrip("./") for d in deps}
            if norm_imp in norm_tests and (norm_deps & changed_set):
                direct.add(norm_imp)
        if not direct:
            raise EmptyTestSliceError("no 1-hop tests matched")
        return tuple(sorted(direct))

    mod.__dict__["select_impacted_tests"] = one_hop_select


def _bug_return_empty_tuple_on_zero_tests(mod: ModuleType) -> None:
    orig_select = mod.select_impacted_tests

    def silent_empty_select(
        import_graph: Mapping[str, AbstractSet[str]],
        changed_files: Iterable[str],
        all_tests: AbstractSet[str],
        global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS,
    ) -> tuple[str, ...]:
        try:
            res: tuple[str, ...] = orig_select(
                import_graph,
                changed_files,
                all_tests,
                global_triggers,
            )
            return res
        except EmptyTestSliceError:
            return ()

    mod.__dict__["select_impacted_tests"] = silent_empty_select


def _bug_ignore_global_trigger_files(mod: ModuleType) -> None:
    orig_select = mod.select_impacted_tests

    def no_trigger_select(
        import_graph: Mapping[str, AbstractSet[str]],
        changed_files: Iterable[str],
        all_tests: AbstractSet[str],
        global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS,
    ) -> tuple[str, ...]:
        filtered_changes = [
            c
            for c in changed_files
            if not c.replace("\\", "/").endswith("conftest.py")
            and c.replace("\\", "/").lstrip("./") not in global_triggers
        ]
        if not filtered_changes:
            # Pretend only the lexicographically first test ran instead of full suite
            norm_tests = sorted(t.replace("\\", "/").lstrip("./") for t in all_tests)
            return (norm_tests[0],) if norm_tests else ()
        res: tuple[str, ...] = orig_select(
            import_graph,
            filtered_changes,
            all_tests,
            frozenset(),
        )
        return res

    mod.__dict__["select_impacted_tests"] = no_trigger_select


SEEDED_BUGS: dict[str, Callable[[ModuleType], None]] = {
    "ignore_relative_imports": _bug_ignore_relative_imports,
    "direct_one_hop_reverse_only": _bug_direct_one_hop_reverse_only,
    "return_empty_tuple_on_zero_tests": _bug_return_empty_tuple_on_zero_tests,
    "ignore_global_trigger_files": _bug_ignore_global_trigger_files,
}
