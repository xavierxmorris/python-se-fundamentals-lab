"""Gate 5 runtime contention & rolling-deploy invariant check for M15 Distributed State."""

from __future__ import annotations

import tempfile
import threading
from pathlib import Path


def run_check(module_dir: Path) -> tuple[bool, str]:
    if not (module_dir / "drill_a_core.py").is_file():
        return False, "missing drill_a_core.py"

    try:
        import drill_a_core
    except Exception as exc:
        return False, f"failed to import drill_a_core: {exc}"

    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            db_path = Path(tmp_dir) / "gate5_m15.db"

            # Warm schema once
            with drill_a_core.open_distributed_db(db_path) as init_conn:
                store = drill_a_core.OptimisticVersionStore(init_conn)
                store.put_initial("counter", "0")
                store.configure_tenant_quota("acme", 5)
                queue = drill_a_core.SkipLockedWorkQueue(init_conn)
                for i in range(12):
                    queue.enqueue(f"item-{i:02d}", f'{{"i":{i}}}')

            # 12-thread concurrent CAS + atomic quota + SKIP LOCKED claim hammer
            worker_count = 12
            barrier = threading.Barrier(worker_count)
            lock = threading.Lock()
            cas_wins = [0]
            cas_conflicts = [0]
            quota_grants = [0]
            claimed_ids: list[str] = []
            errors: list[BaseException] = []

            def worker(idx: int) -> None:
                try:
                    barrier.wait(timeout=5.0)
                    with drill_a_core.open_distributed_db(db_path) as w_conn:
                        w_store = drill_a_core.OptimisticVersionStore(w_conn)
                        w_queue = drill_a_core.SkipLockedWorkQueue(w_conn)

                        snap = w_store.get("counter")
                        try:
                            w_store.cas_update(
                                "counter",
                                expected_version=snap.version,
                                new_value_json=str(int(snap.value_json) + 1),
                            )
                            with lock:
                                cas_wins[0] += 1
                        except drill_a_core.OptimisticConflictError:
                            with lock:
                                cas_conflicts[0] += 1

                        try:
                            w_store.reserve_quota_atomic("acme", 1)
                            with lock:
                                quota_grants[0] += 1
                        except drill_a_core.QuotaExceededError:
                            pass

                        claimed = w_queue.claim_next_unlocked(
                            f"w-{idx}",
                            now_sec=1_000.0,
                            lease_ttl_sec=60.0,
                        )
                        if claimed is not None:
                            with lock:
                                claimed_ids.append(claimed.item_id)
                except BaseException as exc:
                    with lock:
                        errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(worker_count)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            if errors:
                return False, f"12-thread contention raised unexpected error: {errors[0]!r}"
            if cas_wins[0] + cas_conflicts[0] != worker_count or cas_wins[0] < 1:
                return False, f"invalid CAS accounting: wins={cas_wins[0]}, conflicts={cas_conflicts[0]}"
            if quota_grants[0] != 5:
                return False, f"expected exactly 5 quota grants under 12-thread contention, got {quota_grants[0]}"
            if len(set(claimed_ids)) != 12 or len(claimed_ids) != 12:
                return False, f"expected 12 unique SKIP LOCKED claims, got {claimed_ids!r}"

            with drill_a_core.open_distributed_db(db_path) as check_conn:
                final_rec = drill_a_core.OptimisticVersionStore(check_conn).get("counter")
                if int(final_rec.value_json) != cas_wins[0] or final_rec.version != 1 + cas_wins[0]:
                    return False, f"lost update detected: record={final_rec!r}, wins={cas_wins[0]}"

                # Verify interleaved V1 + V2 rolling-deploy traffic across Phases 1-4
                mig = drill_a_core.ExpandContractMigrator(check_conn, initial_v1_nodes=1)
                v1 = drill_a_core.V1NodeSimulator(check_conn)
                v2 = drill_a_core.V2NodeSimulator(check_conn)
                v1.write("m-1", "acme:v1user", "Before expand")
                mig.expand()
                v1.write("m-2", "acme:v1user2", "During expand")
                mig.enable_dual_write()
                v2.write("m-3", "acme", "v2user", "During dual-write")
                if v1.read("m-3").principal_id != "v2user" or v2.read("m-1").principal_id != "v1user":
                    return False, "rolling V1/V2 cross-read failed during dual-write"
                while mig.status().unbackfilled_count > 0:
                    mig.backfill_chunk(1)
                mig.set_active_v1_nodes(0)
                st = mig.contract()
                if st.phase != "contracted" or v2.read("m-2").principal_id != "v1user2":
                    return False, f"post-contract verification failed: {st!r}"

    except Exception as exc:
        return False, f"Gate 5 distributed state verification failed: {exc}"

    return (
        True,
        "12-thread contention passed (0 lost updates, 5/5 exact quota grants, 12/12 SKIP LOCKED claims) "
        "and Phases 1-4 V1/V2 rolling migration succeeded with 0 errors",
    )
