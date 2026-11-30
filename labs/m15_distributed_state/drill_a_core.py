"""M15 Drill A (Cold-Turkey Core): MVCC CAS, Skip-Locked Queues & Expand-Contract Migrations.

Implement the following public surface without reading acceptance tests:

1. Exceptions & Frozen Slotted Dataclasses:
   - `class OptimisticConflictError(Exception)`
   - `class QuotaExceededError(Exception)`
   - `class UnsafeContractError(Exception)`
   - `@dataclass(slots=True, frozen=True) class VersionedRecord(key: str, value_json: str, version: int)`
   - `@dataclass(slots=True, frozen=True) class ClaimedWorkItem(item_id: str, payload_json: str, worker_id: str, fence_token: int, lease_expires_at: float)`
   - `@dataclass(slots=True, frozen=True) class MigrationStatus(phase: Literal["v1_only", "expanded", "dual_write", "contracted"], unbackfilled_count: int, active_v1_nodes: int)`
   - `@dataclass(slots=True, frozen=True) class OwnershipRow(record_id: str, tenant_id: str, principal_id: str, title: str)`

2. `@contextmanager def open_distributed_db(db_path: Path) -> Generator[sqlite3.Connection]`:
   - Opens `sqlite3.connect(db_path, timeout=10.0, isolation_level=None)` configured with
     WAL mode, `busy_timeout=10000`, and `foreign_keys=ON`, closing cleanly in `finally:`.

3. `class OptimisticVersionStore`:
   - `put_initial(self, key: str, value_json: str) -> VersionedRecord` (`version=1`, raises
     `OptimisticConflictError` if `key` already exists).
   - `get(self, key: str) -> VersionedRecord` (`KeyError` if missing).
   - `cas_update(self, key: str, *, expected_version: int, new_value_json: str) -> VersionedRecord`:
     executes atomic `UPDATE ... SET value_json = ?, version = version + 1 WHERE key = ? AND version = ?`
     inside `BEGIN IMMEDIATE`; raises `KeyError` if `key` missing or `OptimisticConflictError`
     if `expected_version` does not match.
   - `configure_tenant_quota(self, tenant_id: str, max_quota: int) -> None`
   - `reserve_quota_atomic(self, tenant_id: str, units: int = 1) -> int`: atomically reserves
     `units` (`>= 1`) inside `BEGIN IMMEDIATE` when `used_quota + units <= max_quota`,
     raising `KeyError` if tenant unconfigured or `QuotaExceededError` if cap would be exceeded.
   - `get_used_quota(self, tenant_id: str) -> int`

4. `class SkipLockedWorkQueue`:
   - `enqueue(self, item_id: str, payload_json: str) -> None`
   - `claim_next_unlocked(self, worker_id: str, *, now_sec: float, lease_ttl_sec: float = 30.0) -> ClaimedWorkItem | None`:
     skips active unexpired leases (`status = 'leased' AND lease_expires_at > now_sec`) to
     claim the earliest available queued or expired-lease row in `seq` order, incrementing
     `fence_token` by 1 (`SKIP LOCKED` non-blocking semantics).
   - `complete_item(self, item_id: str, *, fence_token: int) -> None`: marks `'completed'`
     only when `status = 'leased'` and `fence_token` matches, else `OptimisticConflictError`.

5. `class ExpandContractMigrator`, `class V1NodeSimulator`, `class V2NodeSimulator`:
   - Evolves `task_records` from `legacy_owner` (`"tenant:principal"`) to normalized
     `tenant_id` + `principal_id` columns across 4 zero-downtime phases:
       * Initial (`"v1_only"`): `(record_id, legacy_owner, title)`, `active_v1_nodes = initial_v1_nodes`.
       * `expand() -> MigrationStatus`: adds nullable `tenant_id` and `principal_id` + index
         (`phase="expanded"`).
       * `enable_dual_write() -> MigrationStatus`: marks `phase="dual_write"` (raises
         `UnsafeContractError` if still `"v1_only"`).
       * `backfill_chunk(self, batch_size: int) -> int`: requires `phase == "dual_write"` and
         `batch_size >= 1`; backfills AT MOST `batch_size` rows where `tenant_id IS NULL OR principal_id IS NULL`
         ordered by `record_id ASC`, returning the number of rows updated in this chunk.
       * `set_active_v1_nodes(self, count: int) -> None`
       * `status(self) -> MigrationStatus`
       * `contract() -> MigrationStatus`: requires `phase == "dual_write"`,
         `active_v1_nodes == 0`, and `unbackfilled_count == 0` (raising `UnsafeContractError`
         otherwise); drops `legacy_owner` column via `ALTER TABLE task_records DROP COLUMN legacy_owner`
         and sets `phase="contracted"`.
   - `V1NodeSimulator(conn)` reads/writes `(record_id, legacy_owner, title)` directly.
   - `V2NodeSimulator(conn)` dual-writes `legacy_owner` + `(tenant_id, principal_id)` before
     `"contracted"` (falling back to `legacy_owner` on read if not yet backfilled), and
     reads/writes only `(record_id, tenant_id, principal_id, title)` once `"contracted"`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


class OptimisticConflictError(Exception):
    """Raised when a CAS update or fenced completion loses a concurrent race."""


class QuotaExceededError(Exception):
    """Raised when an atomic quota reservation would exceed the configured tenant limit."""


class UnsafeContractError(Exception):
    """Raised when schema contraction is attempted before dual-write/backfill/v1-drain completes."""


@dataclass(slots=True, frozen=True)
class VersionedRecord:
    key: str
    value_json: str
    version: int


@dataclass(slots=True, frozen=True)
class ClaimedWorkItem:
    item_id: str
    payload_json: str
    worker_id: str
    fence_token: int
    lease_expires_at: float


@dataclass(slots=True, frozen=True)
class MigrationStatus:
    phase: Literal["v1_only", "expanded", "dual_write", "contracted"]
    unbackfilled_count: int
    active_v1_nodes: int


@dataclass(slots=True, frozen=True)
class OwnershipRow:
    record_id: str
    tenant_id: str
    principal_id: str
    title: str


@contextmanager
def open_distributed_db(db_path: Path) -> Generator[sqlite3.Connection]:
    raise NotImplementedError("Implement open_distributed_db in drill_a_core.py")


class OptimisticVersionStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def put_initial(self, key: str, value_json: str) -> VersionedRecord:
        raise NotImplementedError("Implement put_initial in drill_a_core.py")

    def get(self, key: str) -> VersionedRecord:
        raise NotImplementedError("Implement get in drill_a_core.py")

    def cas_update(
        self,
        key: str,
        *,
        expected_version: int,
        new_value_json: str,
    ) -> VersionedRecord:
        raise NotImplementedError("Implement cas_update in drill_a_core.py")

    def configure_tenant_quota(self, tenant_id: str, max_quota: int) -> None:
        raise NotImplementedError("Implement configure_tenant_quota in drill_a_core.py")

    def reserve_quota_atomic(self, tenant_id: str, units: int = 1) -> int:
        raise NotImplementedError("Implement reserve_quota_atomic in drill_a_core.py")

    def get_used_quota(self, tenant_id: str) -> int:
        raise NotImplementedError("Implement get_used_quota in drill_a_core.py")


class SkipLockedWorkQueue:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def enqueue(self, item_id: str, payload_json: str) -> None:
        raise NotImplementedError("Implement enqueue in drill_a_core.py")

    def claim_next_unlocked(
        self,
        worker_id: str,
        *,
        now_sec: float,
        lease_ttl_sec: float = 30.0,
    ) -> ClaimedWorkItem | None:
        raise NotImplementedError("Implement claim_next_unlocked in drill_a_core.py")

    def complete_item(self, item_id: str, *, fence_token: int) -> None:
        raise NotImplementedError("Implement complete_item in drill_a_core.py")


class ExpandContractMigrator:
    def __init__(self, conn: sqlite3.Connection, *, initial_v1_nodes: int = 2) -> None:
        self._conn = conn
        self._initial_v1_nodes = initial_v1_nodes

    def status(self) -> MigrationStatus:
        raise NotImplementedError("Implement status in drill_a_core.py")

    def expand(self) -> MigrationStatus:
        raise NotImplementedError("Implement expand in drill_a_core.py")

    def enable_dual_write(self) -> MigrationStatus:
        raise NotImplementedError("Implement enable_dual_write in drill_a_core.py")

    def backfill_chunk(self, batch_size: int) -> int:
        raise NotImplementedError("Implement backfill_chunk in drill_a_core.py")

    def set_active_v1_nodes(self, count: int) -> None:
        raise NotImplementedError("Implement set_active_v1_nodes in drill_a_core.py")

    def contract(self) -> MigrationStatus:
        raise NotImplementedError("Implement contract in drill_a_core.py")


class V1NodeSimulator:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def write(self, record_id: str, legacy_owner: str, title: str) -> None:
        raise NotImplementedError("Implement V1NodeSimulator.write in drill_a_core.py")

    def read(self, record_id: str) -> OwnershipRow:
        raise NotImplementedError("Implement V1NodeSimulator.read in drill_a_core.py")


class V2NodeSimulator:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def write(self, record_id: str, tenant_id: str, principal_id: str, title: str) -> None:
        raise NotImplementedError("Implement V2NodeSimulator.write in drill_a_core.py")

    def read(self, record_id: str) -> OwnershipRow:
        raise NotImplementedError("Implement V2NodeSimulator.read in drill_a_core.py")
