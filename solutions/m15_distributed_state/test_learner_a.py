"""Reference learner test suite for M15 Drill A (kills 100% of seeded_bugs_a mutants)."""

from __future__ import annotations

from pathlib import Path

import pytest

from drill_a_core import (
    ExpandContractMigrator,
    OptimisticConflictError,
    OptimisticVersionStore,
    QuotaExceededError,
    SkipLockedWorkQueue,
    UnsafeContractError,
    V1NodeSimulator,
    V2NodeSimulator,
    open_distributed_db,
)


def test_cas_update_rejects_stale_expected_version_and_quota_enforced(tmp_path: Path) -> None:
    with open_distributed_db(tmp_path / "cas.db") as conn:
        store = OptimisticVersionStore(conn)
        store.put_initial("k1", "v1")
        store.cas_update("k1", expected_version=1, new_value_json="v2")

        with pytest.raises(OptimisticConflictError):
            store.cas_update("k1", expected_version=1, new_value_json="stale-overwrite")

        assert store.get("k1").value_json == "v2"

        store.configure_tenant_quota("acme", 2)
        assert store.reserve_quota_atomic("acme", 2) == 2
        with pytest.raises(QuotaExceededError):
            store.reserve_quota_atomic("acme", 1)


def test_skip_locked_queue_skips_active_head_and_reclaims_expired(tmp_path: Path) -> None:
    with open_distributed_db(tmp_path / "q.db") as conn:
        queue = SkipLockedWorkQueue(conn)
        queue.enqueue("head", '{"n":1}')
        queue.enqueue("second", '{"n":2}')

        c1 = queue.claim_next_unlocked("w1", now_sec=10.0, lease_ttl_sec=20.0)
        assert c1 is not None and c1.item_id == "head"

        c2 = queue.claim_next_unlocked("w2", now_sec=12.0, lease_ttl_sec=20.0)
        assert c2 is not None and c2.item_id == "second"

        reclaimed = queue.claim_next_unlocked("w3", now_sec=35.0, lease_ttl_sec=20.0)
        assert reclaimed is not None
        assert (reclaimed.item_id, reclaimed.fence_token) == ("head", 2)


def test_expand_contract_blocks_unsafe_contract_and_chunks_backfill(tmp_path: Path) -> None:
    with open_distributed_db(tmp_path / "mig.db") as conn:
        mig = ExpandContractMigrator(conn, initial_v1_nodes=1)
        v1 = V1NodeSimulator(conn)
        v2 = V2NodeSimulator(conn)

        for i in range(6):
            v1.write(f"id-{i}", f"acme:u{i}", f"Title {i}")

        mig.expand()
        mig.enable_dual_write()
        v2.write("id-6", "acme", "u6", "Title 6")
        assert v1.read("id-6").principal_id == "u6"

        # Chunked backfill must update ONLY batch_size=2 rows, NOT all 6
        updated = mig.backfill_chunk(batch_size=2)
        assert updated == 2
        assert mig.status().unbackfilled_count == 4

        # Contraction must fail while unbackfilled rows remain
        with pytest.raises(UnsafeContractError):
            mig.contract()

        while mig.status().unbackfilled_count > 0:
            mig.backfill_chunk(batch_size=2)

        # Contraction must STILL fail while active_v1_nodes == 1
        with pytest.raises(UnsafeContractError):
            mig.contract()

        mig.set_active_v1_nodes(0)
        st = mig.contract()
        assert st.phase == "contracted"
        assert v2.read("id-0").principal_id == "u0"
