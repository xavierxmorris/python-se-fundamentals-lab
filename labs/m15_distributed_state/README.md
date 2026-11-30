# M15 · Distributed State: MVCC Anomalies, `SKIP LOCKED` Queues & Expand-Contract Migrations

## Entry Contract

Moving from single-node persistence (`M09`) to multi-worker services introduces **MVCC concurrency anomalies** and **rolling-deploy schema hazards**. Under `READ COMMITTED`, naive read-then-write updates lose concurrent modifications and concurrent quota checks suffer write skew; head-of-line queue locks stall worker pools without `SKIP LOCKED`; and one-shot `ALTER TABLE DROP/RENAME` migrations crash live `v1` pods during rolling deployments. This module drills **Compare-And-Swap (`CAS`) optimistic locking**, **atomic quota reservation**, **`SKIP LOCKED` lease claiming**, and **4-phase Expand-Contract zero-downtime schema migrations**.

### Exported Surface (`drill_a_core.py` — Cold-Turkey Core, AI OFF)

- Exceptions:
  - `OptimisticConflictError(Exception)`
  - `QuotaExceededError(Exception)`
  - `UnsafeContractError(Exception)`
- Frozen slotted dataclasses:
  - `VersionedRecord(key: str, value_json: str, version: int)`
  - `ClaimedWorkItem(item_id: str, payload_json: str, worker_id: str, fence_token: int, lease_expires_at: float)`
  - `MigrationStatus(phase: Literal["v1_only", "expanded", "dual_write", "contracted"], unbackfilled_count: int, active_v1_nodes: int)`
  - `OwnershipRow(record_id: str, tenant_id: str, principal_id: str, title: str)`
- Connection helper:
  - `@contextmanager def open_distributed_db(db_path: Path) -> Generator[sqlite3.Connection]`
- Core primitives:
  - `OptimisticVersionStore`: `put_initial`, `get`, `cas_update`, `configure_tenant_quota`, `reserve_quota_atomic`, `get_used_quota`
  - `SkipLockedWorkQueue`: `enqueue`, `claim_next_unlocked`, `complete_item`
  - `ExpandContractMigrator` + `V1NodeSimulator` + `V2NodeSimulator`: drives `legacy_owner` (`"tenant:principal"`) -> `tenant_id` + `principal_id` safely across `expand()` -> `enable_dual_write()` -> `backfill_chunk(batch_size)` -> `contract()`.

### Exported Surface (`drill_b_ai_adapter.py` — Spec-First AI Pair)

- `DistributedQuotaCoordinator` and `OneShotMigrationPlan`.
- Eliminate `READ COMMITTED` write-skew quota overruns under concurrent workers and replace destructive one-shot column drops with safe two-step expand-contract orchestration.

## Workflow

1. **Drill A (AI OFF):** Implement `drill_a_core.py` from its docstring contract, then write tests in `test_learner_a.py` (covering CAS `expected_version` conflict detection, `SKIP LOCKED` head-of-line bypass, `UnsafeContractError` while `active_v1_nodes > 0` or unbackfilled rows remain, and bounded `batch_size` chunking) to kill 100% of mutants in `seeded_bugs_a.py`.
2. **Drill B (Spec-First AI Pair):** Audit `drill_b_ai_adapter.py` against `test_acceptance_b.py` and fix both concurrent quota write skew and rolling-deploy migration safety.

## Evaluation Commands

```powershell
.\go.ps1 -Module m15
uv run --no-sync python scripts/eval_module.py m15
```
