"""Reference solution for M16 Drill A: Vertical Slice Planning & Adversarial Diff Auditing."""

from __future__ import annotations

import ast
import heapq
import io
import os
import re
import textwrap
import tokenize
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

type SliceViolationCode = Literal[
    "MISSING_DEPENDENCY",
    "DEPENDENCY_CYCLE",
    "OUT_OF_ORDER_DEPENDENCY",
    "UNTESTED_SLICE",
    "BLAST_RADIUS_EXCEEDED",
    "BREAKING_ORDER",
]

type DiffFindingCode = Literal[
    "TENANT_SCOPE_REMOVED",
    "TEST_ORACLE_WEAKENED",
    "GUARD_STRIPPED",
    "SILENT_EXCEPTION_SWALLOW",
]


@dataclass(slots=True, frozen=True)
class PlannedSlice:
    slice_id: str
    title: str
    files: tuple[str, ...]
    estimated_loc: int
    depends_on: tuple[str, ...] = ()
    provides_symbols: tuple[str, ...] = ()
    consumes_symbols: tuple[str, ...] = ()
    removes_symbols: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class SliceViolation:
    slice_id: str
    code: SliceViolationCode
    message: str


@dataclass(slots=True, frozen=True)
class SlicePlanVerdict:
    valid: bool
    ordered_slice_ids: tuple[str, ...]
    violations: tuple[SliceViolation, ...]


@dataclass(slots=True, frozen=True)
class DiffFinding:
    file: str
    line: int
    code: DiffFindingCode
    message: str


def _norm_path(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _is_test_file(path: str) -> bool:
    norm = _norm_path(path)
    base = os.path.basename(norm)
    return base.startswith("test_") or base.endswith("_test.py")


def _is_prod_py_file(path: str) -> bool:
    norm = _norm_path(path)
    base = os.path.basename(norm)
    return norm.endswith(".py") and not _is_test_file(norm) and base != "conftest.py"


def validate_vertical_slice_plan(
    slices: Sequence[PlannedSlice],
    *,
    max_files_per_slice: int = 6,
    max_loc_per_slice: int = 250,
) -> SlicePlanVerdict:
    violations: list[SliceViolation] = []
    index_by_id = {s.slice_id: idx for idx, s in enumerate(slices)}

    # 1. Per-slice blast radius, test coverage, and missing dependency checks
    for s in slices:
        if (
            len(s.files) == 0
            or len(s.files) > max_files_per_slice
            or s.estimated_loc <= 0
            or s.estimated_loc > max_loc_per_slice
        ):
            violations.append(
                SliceViolation(
                    slice_id=s.slice_id,
                    code="BLAST_RADIUS_EXCEEDED",
                    message=(
                        f"Slice {s.slice_id!r} exceeds blast-radius limits "
                        f"(files={len(s.files)}/{max_files_per_slice}, "
                        f"loc={s.estimated_loc}/{max_loc_per_slice})"
                    ),
                )
            )

        has_prod = any(_is_prod_py_file(f) for f in s.files)
        has_test = any(_is_test_file(f) for f in s.files)
        if has_prod and not has_test:
            violations.append(
                SliceViolation(
                    slice_id=s.slice_id,
                    code="UNTESTED_SLICE",
                    message=f"Slice {s.slice_id!r} modifies production Python code without tests",
                )
            )

        for dep in s.depends_on:
            if dep not in index_by_id:
                violations.append(
                    SliceViolation(
                        slice_id=s.slice_id,
                        code="MISSING_DEPENDENCY",
                        message=f"Slice {s.slice_id!r} depends on unknown slice {dep!r}",
                    )
                )

    # 2. Topological sort & cycle detection (Kahn's algorithm preserving input priority)
    in_degree: dict[str, int] = {s.slice_id: 0 for s in slices}
    dependents: dict[str, list[str]] = {s.slice_id: [] for s in slices}
    for s in slices:
        for dep in s.depends_on:
            if dep in index_by_id:
                in_degree[s.slice_id] += 1
                dependents[dep].append(s.slice_id)

    heap: list[tuple[int, str]] = [
        (index_by_id[s.slice_id], s.slice_id)
        for s in slices
        if in_degree[s.slice_id] == 0
    ]
    heapq.heapify(heap)
    topo_order: list[str] = []
    while heap:
        _, cur_id = heapq.heappop(heap)
        topo_order.append(cur_id)
        for nxt in dependents[cur_id]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(heap, (index_by_id[nxt], nxt))

    cyclic_ids = {sid for sid, deg in in_degree.items() if deg > 0}
    if cyclic_ids:
        for s in slices:
            if s.slice_id in cyclic_ids:
                violations.append(
                    SliceViolation(
                        slice_id=s.slice_id,
                        code="DEPENDENCY_CYCLE",
                        message=f"Slice {s.slice_id!r} participates in a dependency cycle",
                    )
                )
        ordered_ids: tuple[str, ...] = ()
    else:
        ordered_ids = tuple(topo_order)
        for idx, s in enumerate(slices):
            for dep in s.depends_on:
                if dep in index_by_id and index_by_id[dep] >= idx:
                    violations.append(
                        SliceViolation(
                            slice_id=s.slice_id,
                            code="OUT_OF_ORDER_DEPENDENCY",
                            message=(
                                f"Slice {s.slice_id!r} is scheduled before its prerequisite {dep!r}"
                            ),
                        )
                    )

    # 3. Symbol contract ordering (prevent removing a symbol before consumers migrate,
    #    or consuming a newly provided symbol before the slice that provides it)
    all_newly_provided: dict[str, int] = {}
    for idx, s in enumerate(slices):
        for sym in s.provides_symbols:
            all_newly_provided.setdefault(sym, idx)

    for idx, s in enumerate(slices):
        breaking_msgs: list[str] = []
        for rem_sym in s.removes_symbols:
            later_consumers = [
                slices[j].slice_id
                for j in range(idx, len(slices))
                if rem_sym in slices[j].consumes_symbols
            ]
            if later_consumers:
                breaking_msgs.append(
                    f"removes {rem_sym!r} before consumer slice(s) {later_consumers!r} migrate"
                )
        for con_sym in s.consumes_symbols:
            provider_idx = all_newly_provided.get(con_sym)
            if provider_idx is not None and provider_idx > idx:
                breaking_msgs.append(
                    f"consumes {con_sym!r} before provider slice {slices[provider_idx].slice_id!r}"
                )
        for msg in breaking_msgs:
            violations.append(
                SliceViolation(
                    slice_id=s.slice_id,
                    code="BREAKING_ORDER",
                    message=f"Slice {s.slice_id!r} {msg}",
                )
            )

    return SlicePlanVerdict(
        valid=len(violations) == 0,
        ordered_slice_ids=ordered_ids,
        violations=tuple(violations),
    )


@dataclass(slots=True, frozen=True)
class _ParsedHunk:
    new_start: int
    before_lines: tuple[str, ...]
    removed_mask: tuple[bool, ...]
    after_lines: tuple[str, ...]
    added_mask: tuple[bool, ...]
    after_line_numbers: tuple[int, ...]


@dataclass(slots=True, frozen=True)
class _ParsedFileDiff:
    path: str
    hunks: tuple[_ParsedHunk, ...]


_HUNK_HEADER_RE = re.compile(r"^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")


def _parse_unified_diff(unified_diff: str) -> list[_ParsedFileDiff]:
    files: list[_ParsedFileDiff] = []
    cur_path: str | None = None
    cur_hunks: list[_ParsedHunk] = []

    lines = unified_diff.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if line.startswith("--- "):
            if cur_path is not None and cur_hunks:
                files.append(_ParsedFileDiff(path=cur_path, hunks=tuple(cur_hunks)))
                cur_hunks = []
            old_raw = line[4:].strip()
            old_clean = old_raw[2:] if old_raw.startswith("a/") else old_raw
            idx += 1
            if idx < len(lines) and lines[idx].startswith("+++ "):
                new_raw = lines[idx][4:].strip()
                new_clean = new_raw[2:] if new_raw.startswith("b/") else new_raw
                cur_path = _norm_path(old_clean if new_clean == "/dev/null" else new_clean)
                idx += 1
            else:
                cur_path = _norm_path(old_clean)
            continue

        m = _HUNK_HEADER_RE.match(line)
        if m and cur_path is not None:
            new_start = int(m.group(2))
            cur_new_line = new_start
            before_lines: list[str] = []
            removed_mask: list[bool] = []
            after_lines: list[str] = []
            added_mask: list[bool] = []
            after_line_nos: list[int] = []
            idx += 1
            while idx < len(lines):
                hl = lines[idx]
                if hl.startswith("--- ") or _HUNK_HEADER_RE.match(hl) or hl.startswith("diff --git "):
                    break
                if hl.startswith("\\ No newline"):
                    idx += 1
                    continue
                if hl.startswith("-"):
                    before_lines.append(hl[1:])
                    removed_mask.append(True)
                elif hl.startswith("+"):
                    after_lines.append(hl[1:])
                    added_mask.append(True)
                    after_line_nos.append(cur_new_line)
                    cur_new_line += 1
                elif hl.startswith(" "):
                    before_lines.append(hl[1:])
                    removed_mask.append(False)
                    after_lines.append(hl[1:])
                    added_mask.append(False)
                    after_line_nos.append(cur_new_line)
                    cur_new_line += 1
                else:
                    before_lines.append(hl)
                    removed_mask.append(False)
                    after_lines.append(hl)
                    added_mask.append(False)
                    after_line_nos.append(cur_new_line)
                    cur_new_line += 1
                idx += 1

            cur_hunks.append(
                _ParsedHunk(
                    new_start=new_start,
                    before_lines=tuple(before_lines),
                    removed_mask=tuple(removed_mask),
                    after_lines=tuple(after_lines),
                    added_mask=tuple(added_mask),
                    after_line_numbers=tuple(after_line_nos),
                )
            )
            continue

        idx += 1

    if cur_path is not None and cur_hunks:
        files.append(_ParsedFileDiff(path=cur_path, hunks=tuple(cur_hunks)))
    return files


def _try_parse_block_ast(lines: Sequence[str]) -> tuple[ast.AST | None, int]:
    if not lines:
        return None, 0
    dedented = textwrap.dedent("\n".join(lines))
    try:
        return ast.parse(dedented), 0
    except SyntaxError:
        wrapped = "async def __hunk_wrapper__():\n" + textwrap.indent(dedented, "    ")
        try:
            return ast.parse(wrapped), 1
        except SyntaxError:
            return None, 0


def _docstring_line_indices(lines: Sequence[str]) -> set[int]:
    tree, offset = _try_parse_block_ast(lines)
    doc_lines: set[int] = set()
    if tree is not None:
        for node in ast.walk(tree):
            if not isinstance(
                node,
                (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef),
            ) or not node.body:
                continue
            first_stmt = node.body[0]
            if (
                isinstance(first_stmt, ast.Expr)
                and isinstance(first_stmt.value, ast.Constant)
                and isinstance(first_stmt.value.value, str)
            ):
                start_idx = first_stmt.lineno - 1 - offset
                end_idx = (first_stmt.end_lineno or first_stmt.lineno) - 1 - offset
                for line_i in range(max(0, start_idx), min(len(lines), end_idx + 1)):
                    doc_lines.add(line_i)
        return doc_lines

    # Fallback when partial hunk cannot parse as AST: standalone triple-quoted docstring lines
    in_triple: str | None = None
    for idx, raw in enumerate(lines):
        s = raw.strip()
        if in_triple is not None:
            doc_lines.add(idx)
            if s.endswith(in_triple):
                in_triple = None
            continue
        prev = lines[idx - 1].strip() if idx > 0 else ""
        prev_continues_expr = prev.endswith(("(", ",", "=", "+", "\\")) or prev.startswith("return ")
        for quote in ('"""', "'''"):
            if s.startswith(quote) and not prev_continues_expr:
                doc_lines.add(idx)
                if not (len(s) >= 6 and s.endswith(quote)):
                    in_triple = quote
                break
    return doc_lines


def _strip_line_comment_fallback(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx].rstrip()
    return line


def _clean_executable_lines(lines: Sequence[str]) -> list[str]:
    if not lines:
        return []
    doc_idxs = _docstring_line_indices(lines)
    without_docs = ["" if i in doc_idxs else ln for i, ln in enumerate(lines)]
    joined = "\n".join(without_docs)

    comment_spans_by_line: dict[int, int] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(joined).readline):
            if tok.type == tokenize.COMMENT:
                row_0 = tok.start[0] - 1
                col_0 = tok.start[1]
                comment_spans_by_line[row_0] = min(
                    col_0,
                    comment_spans_by_line.get(row_0, col_0),
                )
    except (tokenize.TokenError, IndentationError):
        return [_strip_line_comment_fallback(ln) for ln in without_docs]

    cleaned: list[str] = []
    for idx, ln in enumerate(without_docs):
        cut = comment_spans_by_line.get(idx)
        cleaned.append(ln[:cut].rstrip() if cut is not None else ln)
    return cleaned


_TENANT_SCOPE_RE = re.compile(
    r"\btenant_id\b|(?:WHERE|AND)\b[^\n]*\btenant\b|\.tenant\b\s*==|\btenant\b\s*==",
    re.IGNORECASE,
)

_GUARD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BEGIN IMMEDIATE", re.compile(r"BEGIN\s+IMMEDIATE", re.IGNORECASE)),
    ("Idempotency-Key", re.compile(r"Idempotency-Key", re.IGNORECASE)),
    ('extra="forbid"', re.compile(r"\bextra\s*=\s*['\"]forbid['\"]")),
    ("timeout=", re.compile(r"\btimeout\s*=\s*(?!None\b)[^\s,)]+")),
)


def _anchor_line(hunk: _ParsedHunk) -> int:
    for ln_no, is_add in zip(hunk.after_line_numbers, hunk.added_mask, strict=True):
        if is_add:
            return ln_no
    return hunk.new_start


def _is_falsy_or_empty_return_value(expr: ast.expr | None) -> bool:
    if expr is None:
        return True
    if isinstance(expr, ast.Constant):
        return expr.value in (None, False, "", 0, b"")
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return len(expr.elts) == 0
    if isinstance(expr, ast.Dict):
        return len(expr.keys) == 0
    return False


def _handler_has_raise_or_log(handler: ast.ExceptHandler) -> bool:
    for node in ast.walk(handler):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                if func.value.id in {"log", "logger", "logging"}:
                    return True
            elif isinstance(func, ast.Name) and func.id.startswith("log"):
                return True
    return False


def _find_silent_swallow_lines(
    after_lines: Sequence[str],
    added_mask: Sequence[bool],
    after_line_nos: Sequence[int],
) -> list[int]:
    tree, offset = _try_parse_block_ast(after_lines)
    if tree is None:
        return []
    flagged_lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        h_idx = node.lineno - 1 - offset
        if h_idx < 0 or h_idx >= len(after_lines) or not added_mask[h_idx]:
            continue
        broad = node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}
        )
        if not broad or _handler_has_raise_or_log(node):
            continue
        last_stmt = node.body[-1] if node.body else None
        is_swallow = isinstance(last_stmt, ast.Pass) or (
            isinstance(last_stmt, ast.Expr)
            and isinstance(last_stmt.value, ast.Constant)
            and last_stmt.value.value is Ellipsis
        ) or (
            isinstance(last_stmt, ast.Return)
            and _is_falsy_or_empty_return_value(last_stmt.value)
        )
        if is_swallow:
            flagged_lines.append(after_line_nos[h_idx])
    return flagged_lines


def _count_real_asserts(code: str) -> int:
    count = 0
    for ln in code.splitlines():
        s = ln.strip()
        if s.startswith("assert ") and not re.fullmatch(r"assert\s+True\b.*", s):
            count += 1
    return count


def _count_pytest_raises(code: str) -> int:
    return len(re.findall(r"\bpytest\.raises\s*\(", code))


def _weakens_equality_assertion(removed_exec: str, added_exec: str) -> bool:
    if re.search(r"^\s*assert\s+True\b", added_exec, re.MULTILINE):
        return True
    had_eq = bool(re.search(r"^\s*assert\s+.+==.+", removed_exec, re.MULTILINE))
    now_in = bool(re.search(r"^\s*assert\s+.+\bin\s*\(", added_exec, re.MULTILINE))
    if had_eq and now_in and not re.search(r"^\s*assert\s+.+==.+", added_exec, re.MULTILINE):
        return True
    had_specific_raises = bool(
        re.search(r"pytest\.raises\(\s*(?!Exception\b|BaseException\b)\w+", removed_exec)
    )
    now_broad_raises = bool(
        re.search(r"pytest\.raises\(\s*(?:Exception|BaseException)\b", added_exec)
    )
    return had_specific_raises and now_broad_raises


def audit_agent_diff(unified_diff: str) -> list[DiffFinding]:
    file_diffs = _parse_unified_diff(unified_diff)
    findings: list[DiffFinding] = []

    prod_modified = False
    for fd in file_diffs:
        if not _is_prod_py_file(fd.path):
            continue
        for hunk in fd.hunks:
            b_clean = _clean_executable_lines(hunk.before_lines)
            a_clean = _clean_executable_lines(hunk.after_lines)
            rem_exec = "\n".join(
                ln for ln, is_rem in zip(b_clean, hunk.removed_mask, strict=True) if is_rem and ln.strip()
            )
            add_exec = "\n".join(
                ln for ln, is_add in zip(a_clean, hunk.added_mask, strict=True) if is_add and ln.strip()
            )
            if rem_exec != add_exec:
                prod_modified = True
                break

    for fd in file_diffs:
        if _is_prod_py_file(fd.path):
            # Precompute file-level net deltas so intra-file moves do not false-positive
            file_rem_chunks: list[str] = []
            file_add_chunks: list[str] = []
            hunk_exec_pairs: list[tuple[_ParsedHunk, list[str], str, str]] = []

            for hunk in fd.hunks:
                b_clean = _clean_executable_lines(hunk.before_lines)
                a_clean = _clean_executable_lines(hunk.after_lines)
                rem_exec = "\n".join(
                    ln for ln, is_rem in zip(b_clean, hunk.removed_mask, strict=True) if is_rem
                )
                add_exec = "\n".join(
                    ln for ln, is_add in zip(a_clean, hunk.added_mask, strict=True) if is_add
                )
                file_rem_chunks.append(rem_exec)
                file_add_chunks.append(add_exec)
                hunk_exec_pairs.append((hunk, a_clean, rem_exec, add_exec))

            full_rem = "\n".join(file_rem_chunks)
            full_add = "\n".join(file_add_chunks)

            for hunk, a_clean, rem_exec, add_exec in hunk_exec_pairs:
                anchor = _anchor_line(hunk)

                # 1. TENANT_SCOPE_REMOVED
                if (
                    _TENANT_SCOPE_RE.search(rem_exec)
                    and not _TENANT_SCOPE_RE.search(add_exec)
                    and len(_TENANT_SCOPE_RE.findall(full_rem)) > len(_TENANT_SCOPE_RE.findall(full_add))
                ):
                    findings.append(
                        DiffFinding(
                            file=fd.path,
                            line=anchor,
                            code="TENANT_SCOPE_REMOVED",
                            message=f"Removed tenant isolation predicate in {fd.path!r}",
                        )
                    )

                # 2. GUARD_STRIPPED
                stripped_guards: list[str] = []
                for label, pat in _GUARD_PATTERNS:
                    if len(pat.findall(rem_exec)) > len(pat.findall(add_exec)) and len(
                        pat.findall(full_rem)
                    ) > len(pat.findall(full_add)):
                        stripped_guards.append(label)
                if stripped_guards:
                    findings.append(
                        DiffFinding(
                            file=fd.path,
                            line=anchor,
                            code="GUARD_STRIPPED",
                            message=(
                                f"Stripped safety guard(s) {', '.join(stripped_guards)} in {fd.path!r}"
                            ),
                        )
                    )

                # 3. SILENT_EXCEPTION_SWALLOW
                for sw_line in _find_silent_swallow_lines(
                    a_clean,
                    hunk.added_mask,
                    hunk.after_line_numbers,
                ):
                    findings.append(
                        DiffFinding(
                            file=fd.path,
                            line=sw_line,
                            code="SILENT_EXCEPTION_SWALLOW",
                            message=(
                                f"Silent broad exception handler swallows errors in {fd.path!r}"
                            ),
                        )
                    )

        elif prod_modified and _is_test_file(fd.path):
            file_rem_asserts = 0
            file_add_asserts = 0
            file_rem_raises = 0
            file_add_raises = 0
            test_hunks: list[tuple[_ParsedHunk, str, str]] = []

            for hunk in fd.hunks:
                b_clean = _clean_executable_lines(hunk.before_lines)
                a_clean = _clean_executable_lines(hunk.after_lines)
                rem_exec = "\n".join(
                    ln for ln, is_rem in zip(b_clean, hunk.removed_mask, strict=True) if is_rem
                )
                add_exec = "\n".join(
                    ln for ln, is_add in zip(a_clean, hunk.added_mask, strict=True) if is_add
                )
                file_rem_asserts += _count_real_asserts(rem_exec)
                file_add_asserts += _count_real_asserts(add_exec)
                file_rem_raises += _count_pytest_raises(rem_exec)
                file_add_raises += _count_pytest_raises(add_exec)
                test_hunks.append((hunk, rem_exec, add_exec))

            for hunk, rem_exec, add_exec in test_hunks:
                deleted_oracle = (
                    _count_real_asserts(rem_exec) > _count_real_asserts(add_exec)
                    and file_rem_asserts > file_add_asserts
                ) or (
                    _count_pytest_raises(rem_exec) > _count_pytest_raises(add_exec)
                    and file_rem_raises > file_add_raises
                )
                if deleted_oracle or _weakens_equality_assertion(rem_exec, add_exec):
                    findings.append(
                        DiffFinding(
                            file=fd.path,
                            line=_anchor_line(hunk),
                            code="TEST_ORACLE_WEAKENED",
                            message=(
                                f"Test assertions weakened or deleted in {fd.path!r} "
                                "alongside production code modifications"
                            ),
                        )
                    )

    findings.sort(key=lambda f: (f.file, f.line, f.code, f.message))
    return findings
