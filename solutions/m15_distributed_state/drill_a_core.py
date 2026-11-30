"""Reference solution for M15 Drill A: MVCC CAS, Skip-Locked Queues & Expand-Contract Migrations."""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast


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


type MigrationPhase = Literal["v1_only", "expanded", "dual_write", "contracted"]


@dataclass(slots=True, frozen=True)
class MigrationStatus:
    phase: MigrationPhase
    unbackfilled_count: int
    active_v1_nodes: int


@dataclass(slots=True, frozen=True)
class OwnershipRow:
    record_id: str
    tenant_id: str
    principal_id: str
    title: str


def _configure_wal(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA busy_timeout=10000;")
    for attempt in range(20):
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 19:
                raise
            time.sleep(0.005)
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=10000;")


@contextmanager
def _immediate_tx(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    else:
        if conn.in_transaction:
            conn.execute("COMMIT")


@contextmanager
def open_distributed_db(db_path: Path) -> Generator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path, timeout=10.0, isolation_level=None)
    try:
        _configure_wal(conn)
        yield conn
    finally:
        conn.close()


class OptimisticVersionStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS versioned_kv (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    version INTEGER NOT NULL
                )
                """
            )
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_quotas (
                    tenant_id TEXT PRIMARY KEY,
                    max_quota INTEGER NOT NULL,
                    used_quota INTEGER NOT NULL DEFAULT 0
                )
                """
            )

    def put_initial(self, key: str, value_json: str) -> VersionedRecord:
        with _immediate_tx(self._conn) as tx:
            cur = tx.execute(
                """
                INSERT OR IGNORE INTO versioned_kv (key, value_json, version)
                VALUES (?, ?, 1)
                """,
                (key, value_json),
            )
            if cur.rowcount != 1:
                raise OptimisticConflictError(f"Key {key!r} already exists")
            return VersionedRecord(key=key, value_json=value_json, version=1)

    def get(self, key: str) -> VersionedRecord:
        row = self._conn.execute(
            "SELECT key, value_json, version FROM versioned_kv WHERE key = ?",
            (key,),
        ).fetchone()
        if row is None:
            raise KeyError(key)
        return VersionedRecord(key=str(row[0]), value_json=str(row[1]), version=int(row[2]))

    def cas_update(
        self,
        key: str,
        *,
        expected_version: int,
        new_value_json: str,
    ) -> VersionedRecord:
        if isinstance(expected_version, bool) or expected_version < 1:
            raise ValueError("expected_version must be an int >= 1")
        with _immediate_tx(self._conn) as tx:
            exists = tx.execute(
                "SELECT 1 FROM versioned_kv WHERE key = ?",
                (key,),
            ).fetchone()
            if exists is None:
                raise KeyError(key)
            cur = tx.execute(
                """
                UPDATE versioned_kv
                SET value_json = ?, version = version + 1
                WHERE key = ? AND version = ?
                """,
                (new_value_json, key, expected_version),
            )
            if cur.rowcount != 1:
                raise OptimisticConflictError(
                    f"CAS conflict on {key!r} at expected_version={expected_version}"
                )
            return VersionedRecord(
                key=key,
                value_json=new_value_json,
                version=expected_version + 1,
            )

    def configure_tenant_quota(self, tenant_id: str, max_quota: int) -> None:
        if isinstance(max_quota, bool) or max_quota < 0:
            raise ValueError("max_quota must be >= 0")
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                """
                INSERT INTO tenant_quotas (tenant_id, max_quota, used_quota)
                VALUES (?, ?, 0)
                ON CONFLICT(tenant_id) DO UPDATE SET max_quota = excluded.max_quota
                """,
                (tenant_id, max_quota),
            )

    def reserve_quota_atomic(self, tenant_id: str, units: int = 1) -> int:
        if isinstance(units, bool) or units < 1:
            raise ValueError("units must be >= 1")
        with _immediate_tx(self._conn) as tx:
            exists = tx.execute(
                "SELECT 1 FROM tenant_quotas WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if exists is None:
                raise KeyError(tenant_id)
            cur = tx.execute(
                """
                UPDATE tenant_quotas
                SET used_quota = used_quota + ?
                WHERE tenant_id = ? AND used_quota + ? <= max_quota
                """,
                (units, tenant_id, units),
            )
            if cur.rowcount != 1:
                raise QuotaExceededError(f"Quota exceeded for tenant {tenant_id!r}")
            row = tx.execute(
                "SELECT used_quota FROM tenant_quotas WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            assert row is not None
            return int(row[0])

    def get_used_quota(self, tenant_id: str) -> int:
        row = self._conn.execute(
            "SELECT used_quota FROM tenant_quotas WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchone()
        if row is None:
            raise KeyError(tenant_id)
        return int(row[0])


class SkipLockedWorkQueue:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS work_queue (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT NOT NULL UNIQUE,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    lease_owner TEXT,
                    lease_expires_at REAL,
                    fence_token INTEGER NOT NULL DEFAULT 0
                )
                """
            )

    def enqueue(self, item_id: str, payload_json: str) -> None:
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                """
                INSERT INTO work_queue (item_id, payload_json, status, lease_owner, lease_expires_at, fence_token)
                VALUES (?, ?, 'queued', NULL, NULL, 0)
                """,
                (item_id, payload_json),
            )

    def claim_next_unlocked(
        self,
        worker_id: str,
        *,
        now_sec: float,
        lease_ttl_sec: float = 30.0,
    ) -> ClaimedWorkItem | None:
        if (
            isinstance(lease_ttl_sec, bool)
            or not math.isfinite(lease_ttl_sec)
            or lease_ttl_sec <= 0.0
        ):
            raise ValueError("lease_ttl_sec must be a positive finite float")

        with _immediate_tx(self._conn) as tx:
            row = tx.execute(
                """
                SELECT item_id, payload_json, fence_token
                FROM work_queue
                WHERE status != 'completed'
                  AND (status = 'queued' OR lease_expires_at IS NULL OR lease_expires_at <= ?)
                ORDER BY seq ASC
                LIMIT 1
                """,
                (now_sec,),
            ).fetchone()
            if row is None:
                return None

            item_id = str(row[0])
            payload_json = str(row[1])
            next_fence = int(row[2]) + 1
            expires_at = now_sec + lease_ttl_sec
            tx.execute(
                """
                UPDATE work_queue
                SET status = 'leased',
                    lease_owner = ?,
                    lease_expires_at = ?,
                    fence_token = ?
                WHERE item_id = ?
                """,
                (worker_id, expires_at, next_fence, item_id),
            )
            return ClaimedWorkItem(
                item_id=item_id,
                payload_json=payload_json,
                worker_id=worker_id,
                fence_token=next_fence,
                lease_expires_at=expires_at,
            )

    def complete_item(self, item_id: str, *, fence_token: int) -> None:
        with _immediate_tx(self._conn) as tx:
            cur = tx.execute(
                """
                UPDATE work_queue
                SET status = 'completed', lease_owner = NULL, lease_expires_at = NULL
                WHERE item_id = ? AND fence_token = ? AND status = 'leased'
                """,
                (item_id, fence_token),
            )
            if cur.rowcount != 1:
                raise OptimisticConflictError(
                    f"Stale fence_token={fence_token} or inactive lease on {item_id!r}"
                )


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {
        str(row[1])
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def _split_legacy_owner(legacy_owner: str) -> tuple[str, str]:
    if ":" not in legacy_owner:
        raise ValueError(f"Invalid legacy_owner format (expected 'tenant:principal'): {legacy_owner!r}")
    tenant, principal = legacy_owner.split(":", 1)
    if not tenant or not principal:
        raise ValueError(f"Empty tenant or principal in legacy_owner: {legacy_owner!r}")
    return tenant, principal


class ExpandContractMigrator:
    def __init__(self, conn: sqlite3.Connection, *, initial_v1_nodes: int = 2) -> None:
        if isinstance(initial_v1_nodes, bool) or initial_v1_nodes < 0:
            raise ValueError("initial_v1_nodes must be >= 0")
        self._conn = conn
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS task_records (
                    record_id TEXT PRIMARY KEY,
                    legacy_owner TEXT,
                    title TEXT NOT NULL
                )
                """
            )
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS migration_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    phase TEXT NOT NULL,
                    active_v1_nodes INTEGER NOT NULL
                )
                """
            )
            tx.execute(
                """
                INSERT OR IGNORE INTO migration_state (id, phase, active_v1_nodes)
                VALUES (1, 'v1_only', ?)
                """,
                (initial_v1_nodes,),
            )

    def _unbackfilled_count_in_tx(self, conn: sqlite3.Connection, cols: set[str]) -> int:
        if "tenant_id" not in cols or "principal_id" not in cols:
            row = conn.execute("SELECT COUNT(*) FROM task_records").fetchone()
            return int(row[0]) if row is not None else 0
        row = conn.execute(
            """
            SELECT COUNT(*) FROM task_records
            WHERE tenant_id IS NULL OR principal_id IS NULL
            """
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def status(self) -> MigrationStatus:
        state_row = self._conn.execute(
            "SELECT phase, active_v1_nodes FROM migration_state WHERE id = 1"
        ).fetchone()
        assert state_row is not None
        phase = cast(MigrationPhase, str(state_row[0]))
        active_v1 = int(state_row[1])
        cols = _table_columns(self._conn, "task_records")
        unbackfilled = 0 if phase == "contracted" else self._unbackfilled_count_in_tx(self._conn, cols)
        return MigrationStatus(
            phase=phase,
            unbackfilled_count=unbackfilled,
            active_v1_nodes=active_v1,
        )

    def expand(self) -> MigrationStatus:
        with _immediate_tx(self._conn) as tx:
            cols = _table_columns(tx, "task_records")
            if "tenant_id" not in cols:
                tx.execute("ALTER TABLE task_records ADD COLUMN tenant_id TEXT")
            if "principal_id" not in cols:
                tx.execute("ALTER TABLE task_records ADD COLUMN principal_id TEXT")
            tx.execute(
                "CREATE INDEX IF NOT EXISTS idx_task_records_tenant ON task_records(tenant_id)"
            )
            cur_phase = str(
                tx.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()[0]
            )
            if cur_phase == "v1_only":
                tx.execute("UPDATE migration_state SET phase = 'expanded' WHERE id = 1")
        return self.status()

    def enable_dual_write(self) -> MigrationStatus:
        with _immediate_tx(self._conn) as tx:
            cur_phase = str(
                tx.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()[0]
            )
            if cur_phase == "v1_only":
                raise UnsafeContractError("Must call expand() before enable_dual_write()")
            if cur_phase == "expanded":
                tx.execute("UPDATE migration_state SET phase = 'dual_write' WHERE id = 1")
        return self.status()

    def backfill_chunk(self, batch_size: int) -> int:
        if isinstance(batch_size, bool) or batch_size < 1:
            raise ValueError("batch_size must be an integer >= 1")
        with _immediate_tx(self._conn) as tx:
            cur_phase = str(
                tx.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()[0]
            )
            if cur_phase != "dual_write":
                raise UnsafeContractError(
                    f"backfill_chunk requires phase='dual_write', got {cur_phase!r}"
                )
            rows = tx.execute(
                """
                SELECT record_id, legacy_owner
                FROM task_records
                WHERE tenant_id IS NULL OR principal_id IS NULL
                ORDER BY record_id ASC
                LIMIT ?
                """,
                (batch_size,),
            ).fetchall()
            updated = 0
            for raw_id, raw_legacy in rows:
                tenant_id, principal_id = _split_legacy_owner(str(raw_legacy))
                tx.execute(
                    """
                    UPDATE task_records
                    SET tenant_id = ?, principal_id = ?
                    WHERE record_id = ?
                    """,
                    (tenant_id, principal_id, str(raw_id)),
                )
                updated += 1
            return updated

    def set_active_v1_nodes(self, count: int) -> None:
        if isinstance(count, bool) or count < 0:
            raise ValueError("active_v1_nodes count must be >= 0")
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                "UPDATE migration_state SET active_v1_nodes = ? WHERE id = 1",
                (count,),
            )

    def contract(self) -> MigrationStatus:
        with _immediate_tx(self._conn) as tx:
            state_row = tx.execute(
                "SELECT phase, active_v1_nodes FROM migration_state WHERE id = 1"
            ).fetchone()
            assert state_row is not None
            cur_phase = str(state_row[0])
            active_v1 = int(state_row[1])
            if cur_phase == "contracted":
                return MigrationStatus("contracted", 0, active_v1)
            if cur_phase != "dual_write":
                raise UnsafeContractError(
                    f"Cannot contract from phase={cur_phase!r}; must complete dual_write first"
                )
            if active_v1 > 0:
                raise UnsafeContractError(
                    f"Cannot contract while {active_v1} active v1 node(s) remain running"
                )
            cols = _table_columns(tx, "task_records")
            unbackfilled = self._unbackfilled_count_in_tx(tx, cols)
            if unbackfilled > 0:
                raise UnsafeContractError(
                    f"Cannot contract while {unbackfilled} unbackfilled row(s) remain"
                )
            if "legacy_owner" in cols:
                tx.execute("ALTER TABLE task_records DROP COLUMN legacy_owner")
            tx.execute("UPDATE migration_state SET phase = 'contracted' WHERE id = 1")
        return self.status()


class V1NodeSimulator:
    """Simulates a rolling-deploy v1 pod speaking only `legacy_owner`."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def write(self, record_id: str, legacy_owner: str, title: str) -> None:
        _split_legacy_owner(legacy_owner)
        with _immediate_tx(self._conn) as tx:
            tx.execute(
                """
                INSERT INTO task_records (record_id, legacy_owner, title)
                VALUES (?, ?, ?)
                ON CONFLICT(record_id) DO UPDATE SET
                    legacy_owner = excluded.legacy_owner,
                    title = excluded.title
                """,
                (record_id, legacy_owner, title),
            )

    def read(self, record_id: str) -> OwnershipRow:
        row = self._conn.execute(
            "SELECT record_id, legacy_owner, title FROM task_records WHERE record_id = ?",
            (record_id,),
        ).fetchone()
        if row is None:
            raise KeyError(record_id)
        tenant_id, principal_id = _split_legacy_owner(str(row[1]))
        return OwnershipRow(
            record_id=str(row[0]),
            tenant_id=tenant_id,
            principal_id=principal_id,
            title=str(row[2]),
        )


class V2NodeSimulator:
    """Simulates a rolling-deploy v2 pod dual-writing pre-contract and using normalized columns post-contract."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def write(self, record_id: str, tenant_id: str, principal_id: str, title: str) -> None:
        if not tenant_id or not principal_id:
            raise ValueError("tenant_id and principal_id must be non-empty")
        with _immediate_tx(self._conn) as tx:
            cols = _table_columns(tx, "task_records")
            if "legacy_owner" in cols:
                legacy = f"{tenant_id}:{principal_id}"
                tx.execute(
                    """
                    INSERT INTO task_records (record_id, legacy_owner, tenant_id, principal_id, title)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(record_id) DO UPDATE SET
                        legacy_owner = excluded.legacy_owner,
                        tenant_id = excluded.tenant_id,
                        principal_id = excluded.principal_id,
                        title = excluded.title
                    """,
                    (record_id, legacy, tenant_id, principal_id, title),
                )
            else:
                tx.execute(
                    """
                    INSERT INTO task_records (record_id, tenant_id, principal_id, title)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(record_id) DO UPDATE SET
                        tenant_id = excluded.tenant_id,
                        principal_id = excluded.principal_id,
                        title = excluded.title
                    """,
                    (record_id, tenant_id, principal_id, title),
                )

    def read(self, record_id: str) -> OwnershipRow:
        cols = _table_columns(self._conn, "task_records")
        if "legacy_owner" in cols:
            row = self._conn.execute(
                """
                SELECT record_id, tenant_id, principal_id, legacy_owner, title
                FROM task_records WHERE record_id = ?
                """,
                (record_id,),
            ).fetchone()
            if row is None:
                raise KeyError(record_id)
            if row[1] is not None and row[2] is not None:
                t_id, p_id = str(row[1]), str(row[2])
            else:
                t_id, p_id = _split_legacy_owner(str(row[3]))
            return OwnershipRow(
                record_id=str(row[0]),
                tenant_id=t_id,
                principal_id=p_id,
                title=str(row[4]),
            )

        row2 = self._conn.execute(
            """
            SELECT record_id, tenant_id, principal_id, title
            FROM task_records WHERE record_id = ?
            """,
            (record_id,),
        ).fetchone()
        if row2 is None:
            raise KeyError(record_id)
        return OwnershipRow(
            record_id=str(row2[0]),
            tenant_id=str(row2[1]),
            principal_id=str(row2[2]),
            title=str(row2[3]),
        )
