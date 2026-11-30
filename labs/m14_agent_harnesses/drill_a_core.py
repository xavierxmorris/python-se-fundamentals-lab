"""M14 Drill A (Cold-Turkey Core): AST Architecture Gates, `<5s` Test Slices & `AGENTS.md` Verifier.

Implement the following public surface without reading acceptance tests:

1. Constants, Exceptions & Frozen Slotted Dataclasses:
   - `DEFAULT_GLOBAL_TRIGGERS: Final[frozenset[str]] = frozenset({"pyproject.toml", "conftest.py", "uv.lock"})`
   - `class EmptyTestSliceError(Exception)`
   - `@dataclass(slots=True, frozen=True) class LayerRule`:
       * `rule_id: str`
       * `source_prefix: str`
       * `forbidden_prefixes: tuple[str, ...]`
       * `remediation: str`
   - `@dataclass(slots=True, frozen=True) class ArchViolation`:
       * `file: str`
       * `line: int`
       * `rule_id: str`
       * `message: str`
       * `remediation: str`
   - `@dataclass(slots=True, frozen=True) class ContractDriftError`:
       * `line: int`
       * `kind: Literal["missing_path", "unverified_command"]`
       * `token: str`
       * `message: str`

2. `check_architecture_rules(source_tree: Mapping[str, str], layer_rules: Sequence[LayerRule]) -> list[ArchViolation]`:
   - Normalizes module paths (`\\` -> `/`, strips leading `./`).
   - Parses each module with `ast.parse`:
       * Resolves both `ast.Import` and `ast.ImportFrom` (including relative imports with
         `node.level > 0` resolved against the file's package hierarchy, e.g.,
         `from ..infra import db` inside `taskledger/core/planner.py` resolves to
         `taskledger.infra` and `taskledger.infra.db`).
       * Checks matching `LayerRule`s (`norm_file == prefix` or
         `norm_file.startswith(prefix + "/")`) against normalized dotted `forbidden_prefixes`
         (`target == fp` or `target.startswith(fp + ".")`), emitting one `ArchViolation` per
         `(file, line, rule_id, matched_target)`.
       * Detects blocking calls `time.sleep(...)` and `subprocess.run(...)` (via module
         attribute or imported function alias) directly inside `async def` bodies (without
         flagging nested synchronous `def` functions), emitting `rule_id="ARCH-ASYNC-BLOCK"`.
   - Returns violations sorted deterministically by `(file, line, rule_id, message)`.

3. `select_impacted_tests(import_graph: Mapping[str, AbstractSet[str]], changed_files: Iterable[str], all_tests: AbstractSet[str], global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS) -> tuple[str, ...]`:
   - `import_graph` maps `importer_path -> set_of_imported_paths`.
   - Normalizes all paths (`\\` -> `/`, strips leading `./`).
   - Raises `EmptyTestSliceError` if `changed_files` is empty.
   - If any changed file is in `global_triggers` or ends with `"/conftest.py"` (or equals
     `"conftest.py"`), returns all `all_tests` sorted (raising `EmptyTestSliceError` if
     `all_tests` is empty).
   - Computes transitive reverse-dependents from `changed_files` across `import_graph`,
     intersects with `all_tests`, raises `EmptyTestSliceError` if zero tests match, and
     returns `tuple(sorted(matched_tests))`.

4. `validate_agents_md(markdown_text: str, repo_paths: AbstractSet[str], allowed_commands: AbstractSet[str]) -> list[ContractDriftError]`:
   - Extracts command lines inside fenced shell/code blocks (` ``` `, ` ```bash `, ` ```sh `,
     ` ```shell `, ` ```powershell `, ` ```ps1 `): non-empty, non-`#`-comment lines (with
     optional leading `$ ` or `PS> ` stripped) not in `allowed_commands` produce
     `ContractDriftError(line, "unverified_command", cmd, ...)`.
   - Extracts inline backticked spans (`` `...` ``) outside fenced blocks: tokens without
     whitespace, URLs (`://`), code punctuation (`(`, `)`, `=`, `:`, `;`, `[`, `]`),
     wildcards (`*`, `?`), `..`, or placeholders (`<`, `>`, `mXX`) that look like repo paths
     (contain `/` with non-numeric segments, or end with `.py`, `.toml`, `.md`, `.ps1`,
     `.yml`, `.yaml`, `.json`, `.html`) must match an exact normalized path or directory
     prefix in `repo_paths`, else emit `ContractDriftError(line, "missing_path", norm_token, ...)`.
   - Returns errors sorted by `(line, kind, token)`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Final, Literal

DEFAULT_GLOBAL_TRIGGERS: Final[frozenset[str]] = frozenset(
    {"pyproject.toml", "conftest.py", "uv.lock"}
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


def check_architecture_rules(
    source_tree: Mapping[str, str],
    layer_rules: Sequence[LayerRule],
) -> list[ArchViolation]:
    raise NotImplementedError("Implement check_architecture_rules in drill_a_core.py")


def select_impacted_tests(
    import_graph: Mapping[str, AbstractSet[str]],
    changed_files: Iterable[str],
    all_tests: AbstractSet[str],
    global_triggers: AbstractSet[str] = DEFAULT_GLOBAL_TRIGGERS,
) -> tuple[str, ...]:
    raise NotImplementedError("Implement select_impacted_tests in drill_a_core.py")


def validate_agents_md(
    markdown_text: str,
    repo_paths: AbstractSet[str],
    allowed_commands: AbstractSet[str],
) -> list[ContractDriftError]:
    raise NotImplementedError("Implement validate_agents_md in drill_a_core.py")
