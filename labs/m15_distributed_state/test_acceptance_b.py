"""Frozen acceptance suite for M15 Drill B (`DistributedQuotaCoordinator` & `OneShotMigrationPlan`)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from drill_a_core import UnsafeContractError, V1NodeSimulator, V2NodeSimulator, open_distributed_db
from drill_b_ai_adapter import DistributedQuotaCoordinator, OneShotMigrationPlan


def test_quota_coordinator_prevents_concurrent_write_skew_overrun(tmp_path: Path) -> None:
    db_file = tmp_path / "quota_coord.db"
    coord = DistributedQuotaCoordinator(db_file)
    coord.configure_limit("acme", max_active=2)

    barrier = threading.Barrier(6)
    results: list[bool] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker(idx: int) -> None:
        try:
            barrier.wait(timeout=5.0)
            granted = coord.try_claim_slot("acme", f"claim-{idx}")
            with lock:
                results.append(granted)
        except BaseException as exc:
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert sum(1 for ok in results if ok) == 2
    assert coord.active_count("acme") == 2

    # Releasing one slot allows exactly one subsequent claim
    assert coord.release_slot("claim-0") or any(
        coord.release_slot(f"claim-{i}") for i in range(1, 6)
    )
    assert coord.active_count("acme") == 1
    assert coord.try_claim_slot("acme", "claim-reentry") is True
    assert coord.active_count("acme") == 2


def test_rolling_migration_plan_preserves_live_v1_writers_until_drained(tmp_path: Path) -> None:
    db_file = tmp_path / "rolling_plan.db"
    with open_distributed_db(db_file) as conn:
        plan = OneShotMigrationPlan(conn, initial_v1_nodes=2)
        v1 = V1NodeSimulator(conn)
        v2 = V2NodeSimulator(conn)

        for idx in range(5):
            v1.write(f"r-{idx}", f"acme:u{idx}", f"Job {idx}")

        # Step 1: prepare with batch_size=3 leaves 2 unbackfilled rows AND keeps v1 writers working!
        prep_status = plan.run_rolling_step(
            step="prepare",
            active_v1_writers=2,
            batch_size=3,
        )
        assert prep_status.phase == "dual_write"
        assert prep_status.unbackfilled_count == 2

        # Live v1 AND v2 writers must BOTH continue working after prepare!
        v1.write("r-live-v1", "acme:legacy_pod", "Written by live V1 pod")
        v2.write("r-live-v2", "acme", "new_pod", "Written by live V2 pod")
        assert v1.read("r-live-v2").principal_id == "new_pod"
        assert v2.read("r-live-v1").principal_id == "legacy_pod"

        # Step 2a: finalize MUST raise UnsafeContractError while active_v1_writers > 0
        with pytest.raises(UnsafeContractError):
            plan.run_rolling_step(step="finalize", active_v1_writers=1, batch_size=2)

        # Step 2b: once v1 fleet is drained (active_v1_writers=0), finalize drains remaining chunks & contracts
        final_status = plan.run_rolling_step(
            step="finalize",
            active_v1_writers=0,
            batch_size=2,
        )
        assert final_status.phase == "contracted"
        assert final_status.unbackfilled_count == 0
        assert v2.read("r-live-v1").principal_id == "legacy_pod"
