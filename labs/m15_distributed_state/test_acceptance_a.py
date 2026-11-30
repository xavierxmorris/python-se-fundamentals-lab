"""Frozen acceptance suite for M15 Drill A (MVCC CAS, Skip-Locked & Expand-Contract)."""

from __future__ import annotations

from pathlib import Path

import pytest

from drill_a_core import (
    ExpandContractMigrator,
    OptimisticConflictError,
    OptimisticVersionStore,
    OwnershipRow,
    QuotaExceededError,
    SkipLockedWorkQueue,
    UnsafeContractError,
    V1NodeSimulator,
    V2NodeSimulator,
    open_distributed_db,
)


def test_optimistic_cas_prevents_read_committed_lost_updates(tmp_path: Path) -> None:
    db_file = tmp_path / "cas.db"
    with open_distributed_db(db_file) as conn_a, open_distributed_db(db_file) as conn_b:
        store_a = OptimisticVersionStore(conn_a)
        store_b = OptimisticVersionStore(conn_b)

        initial = store_a.put_initial("doc:1", '{"count":1}')
        assert initial.version == 1

        # Both workers read snapshot version 1
        snap_a = store_a.get("doc:1")
        snap_b = store_b.get("doc:1")
        assert snap_a.version == 1 and snap_b.version == 1

        # Worker B commits first -> version 2
        updated_b = store_b.cas_update(
            "doc:1",
            expected_version=snap_b.version,
            new_value_json='{"count":2,"by":"B"}',
        )
        assert updated_b.version == 2

        # Worker A's stale expected_version=1 must fail with OptimisticConflictError
        with pytest.raises(OptimisticConflictError):
            store_a.cas_update(
                "doc:1",
                expected_version=snap_a.version,
                new_value_json='{"count":2,"by":"A"}',
            )

        assert store_a.get("doc:1").value_json == '{"count":2,"by":"B"}'


def test_atomic_quota_reservation_enforces_strict_cap(tmp_path: Path) -> None:
    db_file = tmp_path / "quota.db"
    with open_distributed_db(db_file) as conn:
        store = OptimisticVersionStore(conn)
        store.configure_tenant_quota("acme", 3)
        assert store.reserve_quota_atomic("acme", 2) == 2
        assert store.reserve_quota_atomic("acme", 1) == 3
        with pytest.raises(QuotaExceededError):
            store.reserve_quota_atomic("acme", 1)
        assert store.get_used_quota("acme") == 3


def test_skip_locked_queue_bypasses_active_leases_and_reclaims_expired(tmp_path: Path) -> None:
    db_file = tmp_path / "queue.db"
    with open_distributed_db(db_file) as conn_1, open_distributed_db(db_file) as conn_2:
        q1 = SkipLockedWorkQueue(conn_1)
        q2 = SkipLockedWorkQueue(conn_2)

        q1.enqueue("job-1", '{"seq":1}')
        q1.enqueue("job-2", '{"seq":2}')

        claim_1 = q1.claim_next_unlocked("worker-1", now_sec=100.0, lease_ttl_sec=30.0)
        assert claim_1 is not None
        assert (claim_1.item_id, claim_1.fence_token) == ("job-1", 1)

        # Worker 2 must skip locked job-1 and claim job-2 immediately
        claim_2 = q2.claim_next_unlocked("worker-2", now_sec=105.0, lease_ttl_sec=30.0)
        assert claim_2 is not None
        assert (claim_2.item_id, claim_2.fence_token) == ("job-2", 1)

        # While both leases are active, a 3rd claim returns None cleanly
        assert q2.claim_next_unlocked("worker-3", now_sec=110.0, lease_ttl_sec=30.0) is None

        # Complete job-2 with valid fence_token
        q2.complete_item("job-2", fence_token=claim_2.fence_token)

        # After t=131.0, worker-1's lease on job-1 has expired -> worker-3 reclaims with fence_token=2
        reclaimed = q2.claim_next_unlocked("worker-3", now_sec=131.0, lease_ttl_sec=30.0)
        assert reclaimed is not None
        assert (reclaimed.item_id, reclaimed.fence_token) == ("job-1", 2)

        # Stale worker-1 cannot complete job-1 with outdated fence_token=1
        with pytest.raises(OptimisticConflictError):
            q1.complete_item("job-1", fence_token=claim_1.fence_token)

        q2.complete_item("job-1", fence_token=reclaimed.fence_token)


def test_expand_contract_zero_downtime_rolling_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "migration.db"
    with open_distributed_db(db_file) as conn:
        migrator = ExpandContractMigrator(conn, initial_v1_nodes=2)
        v1 = V1NodeSimulator(conn)
        v2 = V2NodeSimulator(conn)

        # Pre-migration v1 traffic
        for idx in range(5):
            v1.write(f"rec-{idx}", f"acme:user{idx}", f"Task {idx}")
        assert v1.read("rec-0") == OwnershipRow("rec-0", "acme", "user0", "Task 0")

        # Phase 1: Expand
        st1 = migrator.expand()
        assert st1.phase == "expanded" and st1.unbackfilled_count == 5

        # V1 continues writing seamlessly during Phase 1
        v1.write("rec-5", "beta:ops", "Task 5")

        # Phase 2: Dual-Write — interleaved V1 and V2 reads/writes both succeed!
        st2 = migrator.enable_dual_write()
        assert st2.phase == "dual_write" and st2.unbackfilled_count == 6

        v2.write("rec-6", "acme", "alice", "Task 6 from V2")
        assert v1.read("rec-6") == OwnershipRow("rec-6", "acme", "alice", "Task 6 from V2")
        assert v2.read("rec-0") == OwnershipRow("rec-0", "acme", "user0", "Task 0")

        # Contraction blocked while unbackfilled rows remain
        with pytest.raises(UnsafeContractError):
            migrator.contract()

        # Phase 3: Chunked backfill respects batch_size strictly
        assert migrator.backfill_chunk(batch_size=4) == 4
        assert migrator.status().unbackfilled_count == 2
        assert migrator.backfill_chunk(batch_size=4) == 2
        assert migrator.status().unbackfilled_count == 0

        # Contraction STILL blocked while active_v1_nodes > 0!
        with pytest.raises(UnsafeContractError):
            migrator.contract()

        # Drain v1 fleet -> Phase 4 Contract drops legacy_owner column cleanly
        migrator.set_active_v1_nodes(0)
        st4 = migrator.contract()
        assert st4.phase == "contracted"

        cols = [str(r[1]) for r in conn.execute("PRAGMA table_info(task_records)").fetchall()]
        assert "legacy_owner" not in cols

        # V2 continues reading historical + new rows cleanly post-contraction
        assert v2.read("rec-0") == OwnershipRow("rec-0", "acme", "user0", "Task 0")
        v2.write("rec-7", "gamma", "bob", "Post-contract V2 task")
        assert v2.read("rec-7") == OwnershipRow("rec-7", "gamma", "bob", "Post-contract V2 task")
