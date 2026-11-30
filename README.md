# Python 3.14 & Software Engineering Fundamentals Lab (AI Era)

A complete **16-module hands-on workshop** (`M01`–`M16` across 4 layers, **80 automated gates**, 60–90 minutes per block) for polishing the Python 3.14 and Software Engineering fundamentals that matter *most* when working with coding agents.

Every module combines:
1. **10m Mental Model & ROI Map** — what to write cold vs. what to delegate to AI, plus the classic AI failure mode.
2. **35m Drill A: Cold-Turkey Core (AI OFF)** — implement core invariants from a blank docstring contract (`drill_a_core.py`) and write adversarial tests (`test_learner_a.py`).
3. **25m Drill B: Spec-First AI Pair** — write strict `Protocol`/type contracts and regression tests first, then remediate a flawed AI-generated component (`drill_b_ai_adapter.py`).
4. **15m 5-Stage Automated Evaluation Gate** — `ruff check`, `pyright --strict`, frozen `pytest` oracle, **100% seeded-bug mutation kill rate**, and module-specific runtime invariant checks.

---

## Workshop Guides

- **[`WORKSHOP.md`](./WORKSHOP.md)** — Full 16-module curriculum, 80/20 Human-vs-AI Time-ROI matrix, 4-layer dependency learning graph, drill briefs, and step-by-step evaluation guides.
- **[`docs/WORKSHOP.html`](./docs/WORKSHOP.html)** — Self-contained interactive HTML workshop handbook.
- **[`AGENTS.md`](./AGENTS.md)** — Executable repository invariants, layer boundaries, 5-stage gate commands, and non-goals for coding agents.

---

## Quickstart

Requires **Python 3.14** (compatible `>=3.12` for tooling, tested on CPython 3.14) and **[`uv`](https://docs.astral.sh/uv/)**. Zero external servers, cloud keys, or Docker required.

```powershell
# 1. Install dev/lab toolchain (.venv: pytest, hypothesis, ruff, pyright, pydantic, httpx)
uv sync

# 2. Verify environment, non-vacuous starter gates, and all 16 reference solutions (80/80 gates)
.\go.ps1 -Check

# 3. Evaluate your working code on any module (m01 .. m16)
.\go.ps1 -Module m01
.\go.ps1 -Module m13

# Cross-platform Python CLI equivalents:
uv run python scripts/eval_module.py m01
uv run python scripts/eval_module.py all --use-solutions
uv run python scripts/verify_all.py
```

---

## Curriculum & Module Index (`taskledger` Spine — 4 Layers, 16 Modules, 80 Gates)

All 16 modules share the **`taskledger`** domain (a local durable task, wire-gateway, and agent-governed execution engine), with decoupled entry contracts so modules work sequentially (`M01 -> M16`) or standalone:

| Layer | Module | Topic & Core Primitives | Lab Directory |
|---|---|---|---|
| **Layer 1 · Core Mental Models** | **M01** | Object Model, Mutability, Aliasing, Identity, Hashing & Copy Semantics | [`labs/m01_object_model`](./labs/m01_object_model/README.md) |
| **Layer 1 · Core Mental Models** | **M02** | Collections, Algorithmic Complexity (`deque`/`heapq`/`bisect`) & `slots=True` | [`labs/m02_collections_complexity`](./labs/m02_collections_complexity/README.md) |
| **Layer 1 · Core Mental Models** | **M03** | Domain Modeling, Invariants, State Machines & Parse-Don't-Validate | [`labs/m03_domain_invariants`](./labs/m03_domain_invariants/README.md) |
| **Layer 2 · Contracts & Architecture** | **M04** | Python 3.14 Static Typing: PEP 695 Generics, `Protocol`, Unions & `TypeIs` | [`labs/m04_static_typing`](./labs/m04_static_typing/README.md) |
| **Layer 2 · Contracts & Architecture** | **M05** | Lazy Generators (`yield`), `ExitStack` Lifecycles & `ExceptionGroup` / `except*` | [`labs/m05_lifecycles_generators`](./labs/m05_lifecycles_generators/README.md) |
| **Layer 2 · Contracts & Architecture** | **M06** | Modular Architecture: Deep Modules & Functional Core / Imperative Shell | [`labs/m06_modular_architecture`](./labs/m06_modular_architecture/README.md) |
| **Layer 2 · Contracts & Architecture** | **M07** | Executable Verification: Contract Fakes, Golden Masters & `Hypothesis` | [`labs/m07_verification_harnesses`](./labs/m07_verification_harnesses/README.md) |
| **Layer 3 · Concurrency & Resilience** | **M08** | Structured Concurrency: `asyncio.TaskGroup`, Cancellation & Backpressure | [`labs/m08_structured_concurrency`](./labs/m08_structured_concurrency/README.md) |
| **Layer 3 · Concurrency & Resilience** | **M09** | State, ACID Transactions (`sqlite3` WAL / `BEGIN IMMEDIATE`), Idempotency & Fencing | [`labs/m09_transactions_idempotency`](./labs/m09_transactions_idempotency/README.md) |
| **Layer 3 · Concurrency & Resilience** | **M10** | Packaging (`uv`), Profiling (`tracemalloc`) & `contextvars` Span Telemetry | [`labs/m10_packaging_profiling_otel`](./labs/m10_packaging_profiling_otel/README.md) |
| **Layer 3 · Concurrency & Resilience** | **M11** | Security & Trust Boundaries: `Path.resolve`, `argv`, SQL & Untrusted Output Gates | [`labs/m11_security_boundaries`](./labs/m11_security_boundaries/README.md) |
| **Layer 3 · Concurrency & Resilience** | **M12** | Scientific Debugging, Trace-Driven RCA & End-to-End `TaskLedger` Audit Capstone | [`labs/m12_debugging_capstone`](./labs/m12_debugging_capstone/README.md) |
| **Layer 4 · Agentic Steering & Boundaries** | **M13** | Wire Contracts: Strict `Pydantic v2` Envelopes/Schemas & `httpx` Timeouts/Retries | [`labs/m13_wire_contracts`](./labs/m13_wire_contracts/README.md) |
| **Layer 4 · Agentic Steering & Boundaries** | **M14** | Agent Harnesses: `<5s` Test Slices, AST Architecture Gates & `AGENTS.md` Verifier | [`labs/m14_agent_harnesses`](./labs/m14_agent_harnesses/README.md) |
| **Layer 4 · Agentic Steering & Boundaries** | **M15** | Distributed State: MVCC CAS, `SKIP LOCKED` Queues & Expand-Contract Migrations | [`labs/m15_distributed_state`](./labs/m15_distributed_state/README.md) |
| **Layer 4 · Agentic Steering & Boundaries** | **M16** | Task Slicing & Adversarial Diff Auditing: Vertical DAGs & Semantic PR Bug Gates | [`labs/m16_slicing_diff_audit`](./labs/m16_slicing_diff_audit/README.md) |

---

## Repository Layout

```text
python-se-fundamentals-lab/
├── AGENTS.md                   # Repository invariants, gate commands, layer boundaries & non-goals
├── WORKSHOP.md                 # Full 16-module workshop guide & evaluation rubrics
├── docs/WORKSHOP.html          # Self-contained HTML workshop guide
├── pyproject.toml              # uv config + strict pyright, ruff, pytest, hypothesis, pydantic, httpx
├── go.ps1                      # PowerShell runner (-Check, -Module <id>, -VerifySolutions)
├── scripts/
│   ├── eval_module.py          # 5-stage isolated module evaluator (--use-solutions supported)
│   └── verify_all.py           # Proves starters fail non-vacuously + 16/16 solutions pass 80/80 gates
├── labs/                       # Learner workspaces (m01_object_model .. m16_slicing_diff_audit)
│   └── mXX_<slug>/
│       ├── README.md           # Module entry contract, signatures, and eval command
│       ├── drill_a_core.py     # Cold-Turkey Core surface (AI OFF)
│       ├── test_learner_a.py   # Learner test suite (must kill 100% of seeded_bugs_a.py)
│       ├── seeded_bugs_a.py    # Realistic subtle mutants swapped in during Gate 4
│       ├── drill_b_ai_adapter.py # Plausible flawed AI-generated component to harden
│       ├── test_acceptance_a.py  # Frozen acceptance suite for Drill A
│       ├── test_acceptance_b.py  # Frozen acceptance suite for Drill B
│       └── runtime_check.py    # Gate 5 non-functional & AST/memory/concurrency invariant check
└── solutions/                  # Verified reference implementations (spoiler-isolated)
    └── mXX_<slug>/
        ├── drill_a_core.py
        ├── test_learner_a.py
        └── drill_b_ai_adapter.py
```

---

## The 5-Stage Evaluation Gate

Every `uv run python scripts/eval_module.py mXX` run copies the module into an isolated temporary directory and enforces all five stages (80 gates across 16 modules):

1. **Gate 1 — `ruff check`**: Zero lint errors, unused bindings, mutable defaults, or style defects.
2. **Gate 2 — `pyright --strict`**: Full strict static type checking across Python 3.14 syntax.
3. **Gate 3 — Frozen Oracle (`pytest`)**: Passes all hidden/frozen boundary tests in `test_acceptance_a.py` and `test_acceptance_b.py`.
4. **Gate 4 — Seeded-Bug Mutation Kill Rate (`100%`)**: Your `test_learner_a.py` passes on your code *and* fails on **every** subtle mutant in `seeded_bugs_a.py`.
5. **Gate 5 — Runtime Invariant (`runtime_check.py`)**: Enforces module-specific non-functional guarantees (`slots=True`, `tracemalloc` ceilings, AST bans, zero leaked `asyncio` tasks, SQLite `BEGIN IMMEDIATE` contention safety, `contextvars` isolation, recursive strict JSON Schema / `MockTransport` matrices, `<250ms` AST/slice harness benchmarks, interleaved `v1`/`v2` rolling migrations, and 100% adversarial diff precision/recall).

---

## Honesty Notes

- Passing all 16 modules (**80/80 gates**) proves both **timeless Python 3.14 & single-service SE fundamentals (`M01`–`M12`)** and **agentic boundary engineering (`M13`–`M16`)**: strict `Pydantic v2` + `httpx` wire contracts, `<5s` self-correcting agent harnesses, MVCC CAS / `SKIP LOCKED` + zero-downtime expand-contract schema migrations, and vertical task slicing + adversarial diff auditing.
- All exercises run 100% offline using `httpx.MockTransport` and deterministic multi-connection SQLite snapshot harnesses rather than live cloud endpoints or external PostgreSQL clusters; always rehearse final production DDL (`lock_timeout`, `statement_timeout`, `CREATE INDEX CONCURRENTLY`) and IAM policies in a live staging environment before cutover.

