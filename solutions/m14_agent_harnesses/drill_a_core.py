"""Reference solution for M14 Drill A: AST Architecture Gates, Test Slices & AGENTS.md Verifier."""

from __future__ import annotations

import ast
import re
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Final, Literal

DEFAULT_GLOBAL_TRIGGERS: Final[frozenset[str]] = frozenset(
    {"pyproject.toml", "conftest.py", "uv.lock"}
)

_REPO_EXTENSIONS: Final[tuple[str, ...]] = (
    ".py",
    ".toml",
    ".md",
    ".ps1",
    ".yml",
    ".yaml",
    ".json",
    ".html",
)

_FENCE_LANGS: Final[frozenset[str]] = frozenset(
    {"", "bash", "sh", "shell", "powershell", "ps1", "console"}
)


class EmptyTestSliceError(Exception):
    """Raised when test-slice selection resolves zero runnable test targets."""


@dataclass(slots=True, frozen=True)
class LayerRule:
    rule_id: str
    source_prefix: str
    forbidden_prefixes: tuple[str, ...]
    remediation: str


@dataclass(slots=True, frozen=True)
class ArchViolation:
    file: str
    line: int
    rule_id: str
    message: str
    remediation: str


@dataclass(slots=True, frozen=True)
class ContractDriftError:
    line: int
    kind: Literal["missing_path", "unverified_command"]
    token: str
    message: str


def _norm_path(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def _package_parts(norm_file: str) -> list[str]:
    parts = [p for p in norm_file.split("/") if p]
    if not parts:
        return []
    if parts[-1] == "__init__.py":
        return parts[:-1]
    return parts[:-1]


def _resolve_import_targets(
    node: ast.Import | ast.ImportFrom,
    pkg_parts: list[str],
) -> list[str]:
    targets: list[str] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            targets.append(alias.name)
        return targets

    if node.level == 0:
        base = node.module or ""
    else:
        up = node.level - 1
        anchor = pkg_parts[: max(0, len(pkg_parts) - up)] if up <= len(pkg_parts) else []
        mod_parts = [p for p in (node.module or "").split(".") if p]
        base = ".".join([*anchor, *mod_parts])

    if base:
        targets.append(base)
    for alias in node.names:
        if alias.name != "*":
            targets.append(f"{base}.{alias.name}" if base else alias.name)
    return targets


def _matches_forbidden(target: str, raw_forbidden: str) -> bool:
    fp = _norm_path(raw_forbidden).replace("/", ".").strip(".")
    return bool(fp) and (target == fp or target.startswith(f"{fp}."))


def _scan_async_blocking_calls(
    tree: ast.AST,
    norm_file: str,
) -> list[ArchViolation]:
    time_mod_aliases: set[str] = set()
    subproc_mod_aliases: set[str] = set()
    direct_blocking_aliases: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name
                if alias.name == "time":
                    time_mod_aliases.add(bound)
                elif alias.name == "subprocess":
                    subproc_mod_aliases.add(bound)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module == "time":
                for alias in node.names:
                    if alias.name == "sleep":
                        direct_blocking_aliases[alias.asname or alias.name] = "time.sleep"
            elif node.module == "subprocess":
                for alias in node.names:
                    if alias.name == "run":
                        direct_blocking_aliases[alias.asname or alias.name] = "subprocess.run"

    found: list[ArchViolation] = []

    def walk_scope(node: ast.AST, *, in_async: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.AsyncFunctionDef):
                walk_scope(child, in_async=True)
                continue
            if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                walk_scope(child, in_async=False)
                continue
            if in_async and isinstance(child, ast.Call):
                call_label: str | None = None
                func = child.func
                if isinstance(func, ast.Name) and func.id in direct_blocking_aliases:
                    call_label = direct_blocking_aliases[func.id]
                elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    if func.value.id in time_mod_aliases and func.attr == "sleep":
                        call_label = "time.sleep"
                    elif func.value.id in subproc_mod_aliases and func.attr == "run":
                        call_label = "subprocess.run"
                if call_label is not None:
                    found.append(
                        ArchViolation(
                            file=norm_file,
                            line=child.lineno,
                            rule_id="ARCH-ASYNC-BLOCK",
                            message=(
                                f"Blocking call {call_label!r} inside async def freezes the event loop"
                            ),
                            remediation=(
                                "Use 'await asyncio.sleep(...)' or offload blocking work via "
                                "'asyncio.to_thread(...)' / 'asyncio.create_subprocess_exec(...)'."
                            ),
                        )
                    )
            walk_scope(child, in_async=in_async)

    walk_scope(tree, in_async=False)
    return found


def check_architecture_rules(
    source_tree: Mapping[str, str],
    layer_rules: Sequence[LayerRule],
) -> list[ArchViolation]:
    violations: list[ArchViolation] = []
    seen: set[tuple[str, int, str]] = set()

    for raw_file, source in source_tree.items():
        norm_file = _norm_path(raw_file)
        applicable_rules = [
            rule
            for rule in layer_rules
            if norm_file == _norm_path(rule.source_prefix)
            or norm_file.startswith(f"{_norm_path(rule.source_prefix)}/")
        ]
        tree = ast.parse(source, filename=norm_file)
        pkg_parts = _package_parts(norm_file)

        if applicable_rules:
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    resolved = _resolve_import_targets(node, pkg_parts)
                    for rule in applicable_rules:
                        matched = next(
                            (
                                tgt
                                for tgt in resolved
                                if any(_matches_forbidden(tgt, fp) for fp in rule.forbidden_prefixes)
                            ),
                            None,
                        )
                        key = (norm_file, node.lineno, rule.rule_id)
                        if matched is not None and key not in seen:
                            seen.add(key)
                            violations.append(
                                ArchViolation(
                                    file=norm_file,
                                    line=node.lineno,
                                    rule_id=rule.rule_id,
                                    message=(
                                        f"Forbidden import {matched!r} in {norm_file!r} "
                                        f"(violates {rule.rule_id})"
                                    ),
                                    remediation=rule.remediation,
                                )
                            )

        violations.extend(_scan_async_blocking_calls(tree, norm_file))

    violations.sort(key=lambda v: (v.file, v.line, v.rule_id, v.message))
    return violations


def select_impacted_tests(
    import_graph: Mapping[str, AbstractSet[str]],
    changed_files: Iterable[str],
    all_tests: AbstractSet[str],
    global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS,
) -> tuple[str, ...]:
    norm_tests = {_norm_path(t) for t in all_tests}
    norm_changed = [_norm_path(c) for c in changed_files if _norm_path(c)]
    norm_triggers = {_norm_path(g) for g in global_triggers}

    if not norm_changed:
        raise EmptyTestSliceError("No changed files supplied for test slice selection")

    if any(c in norm_triggers or c == "conftest.py" or c.endswith("/conftest.py") for c in norm_changed):
        if not norm_tests:
            raise EmptyTestSliceError("Global trigger matched, but all_tests is empty")
        return tuple(sorted(norm_tests))

    reverse_deps: dict[str, set[str]] = {}
    for raw_importer, raw_deps in import_graph.items():
        importer = _norm_path(raw_importer)
        for raw_dep in raw_deps:
            dep = _norm_path(raw_dep)
            reverse_deps.setdefault(dep, set()).add(importer)

    visited: set[str] = set(norm_changed)
    queue: deque[str] = deque(norm_changed)
    while queue:
        current = queue.popleft()
        for dependent in reverse_deps.get(current, ()):
            if dependent not in visited:
                visited.add(dependent)
                queue.append(dependent)

    impacted = sorted(node for node in visited if node in norm_tests)
    if not impacted:
        raise EmptyTestSliceError(
            f"Zero runnable tests impacted by changed files: {norm_changed!r}"
        )
    return tuple(impacted)


def _looks_like_repo_path(raw_token: str) -> str | None:
    token = raw_token.strip()
    if not token or any(ch.isspace() for ch in token):
        return None
    if "://" in token or ".." in token or "mXX" in token:
        return None
    if any(ch in token for ch in ("*", "?", "<", ">", "(", ")", "=", ":", ";", "[", "]")):
        return None

    norm = _norm_path(token)
    if not norm:
        return None

    if norm.endswith(_REPO_EXTENSIONS):
        return norm

    if "/" in norm:
        parts = [p for p in norm.split("/") if p]
        if not parts or all(p.isdigit() for p in parts):
            return None
        if all(re.fullmatch(r"v\d+", p) is not None for p in parts):
            return None
        return norm

    return None


def validate_agents_md(
    markdown_text: str,
    repo_paths: AbstractSet[str],
    allowed_commands: AbstractSet[str],
) -> list[ContractDriftError]:
    exact_paths: set[str] = set()
    dir_prefixes: set[str] = set()
    for raw_p in repo_paths:
        np = _norm_path(raw_p)
        if not np:
            continue
        exact_paths.add(np)
        parts = np.split("/")
        for idx in range(1, len(parts)):
            dir_prefixes.add("/".join(parts[:idx]))

    valid_commands = {cmd.strip() for cmd in allowed_commands if cmd.strip()}
    errors: list[ContractDriftError] = []

    in_fence = False
    check_fence_commands = False

    for line_no, line in enumerate(markdown_text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_fence:
                lang = stripped[3:].strip().lower()
                in_fence = True
                check_fence_commands = lang in _FENCE_LANGS
            else:
                in_fence = False
                check_fence_commands = False
            continue

        if in_fence:
            if not check_fence_commands or not stripped or stripped.startswith("#"):
                continue
            cmd = stripped
            for prefix in ("$ ", "PS> "):
                if cmd.startswith(prefix):
                    cmd = cmd[len(prefix) :].strip()
            if cmd not in valid_commands:
                errors.append(
                    ContractDriftError(
                        line=line_no,
                        kind="unverified_command",
                        token=cmd,
                        message=f"Command {cmd!r} is not in allowed verification commands",
                    )
                )
            continue

        for match in re.finditer(r"`([^`]+)`", line):
            candidate = _looks_like_repo_path(match.group(1))
            if candidate is None:
                continue
            if candidate not in exact_paths and candidate not in dir_prefixes:
                errors.append(
                    ContractDriftError(
                        line=line_no,
                        kind="missing_path",
                        token=candidate,
                        message=f"Referenced path {candidate!r} does not exist in repository",
                    )
                )

    errors.sort(key=lambda e: (e.line, e.kind, e.token))
    return errors
