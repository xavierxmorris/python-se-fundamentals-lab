"""Gate 5 runtime benchmark & live `AGENTS.md` drift check for M14 Agent Harnesses."""

from __future__ import annotations

import os
import time
from pathlib import Path


def _collect_repo_paths(repo_root: Path) -> set[str]:
    paths: set[str] = set()
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".hypothesis"}
    for item in repo_root.rglob("*"):
        rel_parts = item.relative_to(repo_root).parts
        if any(part in skip_dirs for part in rel_parts):
            continue
        paths.add("/".join(rel_parts))
    return paths


def run_check(module_dir: Path) -> tuple[bool, str]:
    if not (module_dir / "drill_a_core.py").is_file():
        return False, "missing drill_a_core.py"

    try:
        import drill_a_core
        import drill_b_ai_adapter
    except Exception as exc:
        return False, f"failed to import module files: {exc}"

    # 1. Benchmark AST lint + transitive test selection on a 60-module synthetic repo (<250ms)
    source_tree: dict[str, str] = {}
    import_graph: dict[str, set[str]] = {}
    all_tests: set[str] = set()

    for idx in range(20):
        core_path = f"synth/core/mod_{idx:02d}.py"
        svc_path = f"synth/services/svc_{idx:02d}.py"
        test_path = f"tests/test_svc_{idx:02d}.py"
        source_tree[core_path] = f"VALUE_{idx} = {idx}\n"
        source_tree[svc_path] = f"from synth.core.mod_{idx:02d} import VALUE_{idx}\n"
        source_tree[test_path] = f"from synth.services.svc_{idx:02d} import VALUE_{idx}\n"
        import_graph[core_path] = set()
        import_graph[svc_path] = {core_path}
        import_graph[test_path] = {svc_path}
        all_tests.add(test_path)

    rules = (
        drill_a_core.LayerRule(
            rule_id="ARCH-001",
            source_prefix="synth/core",
            forbidden_prefixes=("sqlite3", "httpx", "synth.services"),
            remediation="Keep synth/core pure.",
        ),
    )

    t0 = time.perf_counter()
    try:
        violations = drill_a_core.check_architecture_rules(source_tree, rules)
        selected = drill_a_core.select_impacted_tests(
            import_graph,
            ["synth/core/mod_07.py"],
            all_tests,
        )
    except Exception as exc:
        return False, f"60-module harness benchmark failed: {exc}"
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    if violations:
        return False, f"expected 0 violations on clean 60-module tree, got {len(violations)}"
    if selected != ("tests/test_svc_07.py",):
        return False, f"unexpected transitive test slice: {selected!r}"
    if elapsed_ms > 250.0:
        return False, f"60-module AST + slice selection took {elapsed_ms:.1f}ms (budget <250ms)"

    # 2. Verify exit-code-5 rejection in InnerLoopGateRunner
    class _Exit5Runner:
        def run_pytest(self, _targets: object) -> int:
            return 5

    gate = drill_b_ai_adapter.InnerLoopGateRunner(layer_rules=rules, pytest_runner=_Exit5Runner())  # type: ignore[arg-type]
    rep = gate.run(
        source_tree=source_tree,
        import_graph=import_graph,
        changed_files=["synth/core/mod_07.py"],
        all_tests=all_tests,
    )
    if rep.passed:
        return False, "InnerLoopGateRunner treated pytest exit code 5 as PASS"

    # 3. Validate this repository's live root AGENTS.md if accessible
    env_root = os.environ.get("TASKLEDGER_REPO_ROOT")
    repo_root = Path(env_root) if env_root else module_dir.parent.parent
    agents_md_path = repo_root / "AGENTS.md"
    if agents_md_path.is_file():
        repo_paths = _collect_repo_paths(repo_root)
        allowed_commands = {
            "uv sync",
            ".\\go.ps1 -Module m01",
            ".\\go.ps1 -VerifySolutions",
            ".\\go.ps1 -Check",
            "uv run python scripts/eval_module.py all --use-solutions",
            "uv run python scripts/verify_all.py",
        }
        drift = drill_a_core.validate_agents_md(
            agents_md_path.read_text(encoding="utf-8"),
            repo_paths,
            allowed_commands,
        )
        if drift:
            return False, f"root AGENTS.md failed drift verification: {drift[0]!r}"

    return (
        True,
        f"60-module AST + 2-hop slice ran in {elapsed_ms:.1f}ms (<250ms), exit-code-5 rejected, "
        "and root AGENTS.md verified",
    )
