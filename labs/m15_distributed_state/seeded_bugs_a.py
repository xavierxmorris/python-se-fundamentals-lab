"""Seeded realistic mutants for M15 Gate 4 mutation testing."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from types import ModuleType

from drill_a_core import (
    ClaimedWorkItem,
    ExpandContractMigrator,
    MigrationStatus,
    OptimisticVersionStore,
    SkipLockedWorkQueue,
    VersionedRecord,
)


def _bug_blind_overwrite_without_cas_predicate(mod: ModuleType) -> None:
    class BuggyVersionStore(OptimisticVersionStore):
        def cas_update(
            self,
            key: str,
            *,
            expected_version: int,
            new_value_json: str,
        ) -> VersionedRecord:
            # Ignores caller's stale expected_version and overwrites current version (lost update!)
            current = self.get(key)
            return super().cas_update(
                key,
                expected_version=current.version,
                new_value_json=new_value_json,
            )

    mod.__dict__["OptimisticVersionStore"] = BuggyVersionStore


def _bug_head_of_line_blocking_instead_of_skip_locked(mod: ModuleType) -> None:
    class BuggyWorkQueue(SkipLockedWorkQueue):
        def claim_next_unlocked(
            self,
            worker_id: str,
            *,
            now_sec: float,
            lease_ttl_sec: float = 30.0,
        ) -> ClaimedWorkItem | None:
            # Inspects ONLY the earliest non-completed item; if leased, returns None instead of skipping!
            conn = next(
                (val for val in vars(self).values() if isinstance(val, sqlite3.Connection)),
                None,
            )
            if conn is not None:
                row = conn.execute(
                    """
                    SELECT status, lease_expires_at
                    FROM work_queue
                    WHERE status != 'completed'
                    ORDER BY seq ASC
                    LIMIT 1
                    """
                ).fetchone()
                if (
                    row is not None
                    and str(row[0]) == "leased"
                    and row[1] is not None
                    and float(row[1]) > now_sec
                ):
                    return None
            return super().claim_next_unlocked(
                worker_id,
                now_sec=now_sec,
                lease_ttl_sec=lease_ttl_sec,
            )

    mod.__dict__["SkipLockedWorkQueue"] = BuggyWorkQueue


def _bug_unsafe_contract_ignores_v1_nodes_and_unbackfilled(mod: ModuleType) -> None:
    class BuggyMigrator(ExpandContractMigrator):
        def contract(self) -> MigrationStatus:
            # Forces backfill and zeroes v1 node count silently instead of raising UnsafeContractError!
            st = self.status()
            if st.phase == "expanded":
                self.enable_dual_write()
            while self.status().unbackfilled_count > 0:
                self.backfill_chunk(10_000)
            if self.status().active_v1_nodes > 0:
                self.set_active_v1_nodes(0)
            return super().contract()

    mod.__dict__["ExpandContractMigrator"] = BuggyMigrator


def _bug_unbounded_full_table_backfill(mod: ModuleType) -> None:
    class BuggyMigrator(ExpandContractMigrator):
        def backfill_chunk(self, batch_size: int) -> int:
            if isinstance(batch_size, bool) or batch_size < 1:
                raise ValueError("batch_size must be >= 1")
            # Ignores batch_size ceiling and backfills up to 1,000,000 rows in one transaction!
            return super().backfill_chunk(1_000_000)

    mod.__dict__["ExpandContractMigrator"] = BuggyMigrator


SEEDED_BUGS: dict[str, Callable[[ModuleType], None]] = {
    "blind_overwrite_without_cas_predicate": _bug_blind_overwrite_without_cas_predicate,
    "head_of_line_blocking_instead_of_skip_locked": _bug_head_of_line_blocking_instead_of_skip_locked,
    "unsafe_contract_ignores_v1_nodes_and_unbackfilled": _bug_unsafe_contract_ignores_v1_nodes_and_unbackfilled,
    "unbounded_full_table_backfill": _bug_unbounded_full_table_backfill,
}
