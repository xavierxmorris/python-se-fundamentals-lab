# AGENTS.md — Repository Invariants & Evaluation Contract

This repository hosts the **16-module Python 3.14 & Software Engineering Fundamentals Lab** (`M01`–`M16`, **80 gates**). Every agent or contributor modifying this repository must preserve the invariants, module isolation boundaries, and verification commands below.

## 1. Repository Structure & Module Isolation

- Root configuration & docs: `pyproject.toml`, `README.md`, `WORKSHOP.md`, `docs/WORKSHOP.html`, `AGENTS.md`, `go.ps1`, `.github/workflows/ci.yml`.
- Evaluation harness: `scripts/eval_module.py` and `scripts/verify_all.py`.
- Learner workspaces (`labs/`) and reference solutions (`solutions/`) across 4 layers:
  - **Layer 1 (Core Mental Models):** `labs/m01_object_model`, `labs/m02_collections_complexity`, `labs/m03_domain_invariants`.
  - **Layer 2 (Contracts, Lifecycles & Architecture):** `labs/m04_static_typing`, `labs/m05_lifecycles_generators`, `labs/m06_modular_architecture`, `labs/m07_verification_harnesses`.
  - **Layer 3 (Concurrency, State & Resilience):** `labs/m08_structured_concurrency`, `labs/m09_transactions_idempotency`, `labs/m10_packaging_profiling_otel`, `labs/m11_security_boundaries`, `labs/m12_debugging_capstone`.
  - **Layer 4 (Agentic Steering & Distributed Boundaries):** `labs/m13_wire_contracts`, `labs/m14_agent_harnesses`, `labs/m15_distributed_state`, `labs/m16_slicing_diff_audit`.
  - Matching reference implementations live under `solutions/m01_object_model` through `solutions/m16_slicing_diff_audit`.

## 2. Hard Invariants

1. **Decoupled Modules:** Each module is evaluated inside an isolated temporary directory by `scripts/eval_module.py`. Never import across `labs/mXX_*` directories or read `solutions/` from `labs/`.
2. **Required Per-Module Files:**
   - Every `labs/<slug>/` directory must contain all 8 files: `labs/<slug>/README.md`, `labs/<slug>/drill_a_core.py`, `labs/<slug>/test_acceptance_a.py`, `labs/<slug>/test_learner_a.py`, `labs/<slug>/seeded_bugs_a.py`, `labs/<slug>/drill_b_ai_adapter.py`, `labs/<slug>/test_acceptance_b.py`, and `labs/<slug>/runtime_check.py`.
   - Every `solutions/<slug>/` directory must contain `solutions/<slug>/drill_a_core.py`, `solutions/<slug>/test_learner_a.py`, and `solutions/<slug>/drill_b_ai_adapter.py`.
3. **Non-Vacuous Starters:** Untouched `labs/<slug>/` workspaces must fail Gate 3 (`labs/<slug>/test_acceptance_a.py` / `labs/<slug>/test_acceptance_b.py`) and Gate 4 (`labs/<slug>/seeded_bugs_a.py` mutation kill rate). Never weaken or delete assertions in `labs/<slug>/test_acceptance_a.py` or `labs/<slug>/test_acceptance_b.py` to turn a failing module green.
4. **100% Reference Solution Parity:** Overlaying `solutions/<slug>/` must pass all 5 gates (`80/80` gates across 16 modules):
   - Gate 1: `ruff check` (`0` violations against `pyproject.toml`).
   - Gate 2: `pyright --strict` (`0` errors, `0` warnings on Python 3.14).
   - Gate 3: Frozen `pytest` acceptance suites (`labs/<slug>/test_acceptance_a.py` + `labs/<slug>/test_acceptance_b.py`).
   - Gate 4: `100%` seeded-bug kill rate (`solutions/<slug>/test_learner_a.py` passes unmutated and fails with exit code `1` on every mutant in `labs/<slug>/seeded_bugs_a.py`).
   - Gate 5: `labs/<slug>/runtime_check.py` `run_check(module_dir)` returns `(True, summary)`.
5. **Zero External Runtime Dependencies:** All tests and `labs/<slug>/runtime_check.py` probes must execute deterministically offline (`httpx.MockTransport`, temporary SQLite WAL files, in-memory AST/diff corpora) without live network sockets, cloud credentials, or Docker containers.

## 3. Verification Commands

Run single-module inner-loop checks first (`<5s`), then full-suite verification before committing:

```powershell
uv sync
.\go.ps1 -Module m01
.\go.ps1 -VerifySolutions
.\go.ps1 -Check
uv run python scripts/eval_module.py all --use-solutions
uv run python scripts/verify_all.py
```

## 4. Non-Goals

- Adding web frameworks (`FastAPI`, `Flask`), ORMs (`SQLAlchemy`), or external broker/database daemons.
- Modifying `labs/<slug>/test_acceptance_a.py`, `labs/<slug>/test_acceptance_b.py`, or `labs/<slug>/seeded_bugs_a.py` when solving a learner drill.
- Committing local virtual environments, private feed lockfiles, SQLite database artifacts, or tool caches.
