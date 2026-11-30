"""Reference solution for M15 Drill B: Hardened `DistributedQuotaCoordinator` & `OneShotMigrationPlan`."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from drill_a_core import ExpandContractMigrator, MigrationStatus, open_distributed_db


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


class DistributedQuotaCoordinator:
    """Write-serialized tenant slot coordinator eliminating READ COMMITTED write skew."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        with open_distributed_db(self._db_path) as conn, _immediate_tx(conn) as tx:
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS quota_limits (
                    tenant_id TEXT PRIMARY KEY,
                    max_active INTEGER NOT NULL
                )
                """
            )
            tx.execute(
                """
                CREATE TABLE IF NOT EXISTS active_claims (
                    claim_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL
                )
                """
            )

    def configure_limit(self, tenant_id: str, max_active: int) -> None:
        if isinstance(max_active, bool) or max_active < 0:
            raise ValueError("max_active must be >= 0")
        with open_distributed_db(self._db_path) as conn, _immediate_tx(conn) as tx:
            tx.execute(
                """
                INSERT INTO quota_limits (tenant_id, max_active) VALUES (?, ?)
                ON CONFLICT(tenant_id) DO UPDATE SET max_active = excluded.max_active
                """,
                (tenant_id, max_active),
            )

    def try_claim_slot(
        self,
        tenant_id: str,
        claim_id: str,
        *,
        after_read_hook: Callable[[], None] | None = None,
    ) -> bool:
        with open_distributed_db(self._db_path) as conn, _immediate_tx(conn) as tx:
            limit_row = tx.execute(
                "SELECT max_active FROM quota_limits WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if limit_row is None:
                raise KeyError(tenant_id)
            limit = int(limit_row[0])

            existing = tx.execute(
                "SELECT tenant_id FROM active_claims WHERE claim_id = ?",
                (claim_id,),
            ).fetchone()
            if existing is not None:
                if str(existing[0]) != tenant_id:
                    raise ValueError(f"claim_id {claim_id!r} belongs to another tenant")
                return True

            cur_row = tx.execute(
                "SELECT COUNT(*) FROM active_claims WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            current = int(cur_row[0]) if cur_row is not None else 0

            if after_read_hook is not None:
                after_read_hook()

            if current >= limit:
                return False

            tx.execute(
                "INSERT INTO active_claims (claim_id, tenant_id) VALUES (?, ?)",
                (claim_id, tenant_id),
            )
            return True

    def release_slot(self, claim_id: str) -> bool:
        with open_distributed_db(self._db_path) as conn, _immediate_tx(conn) as tx:
            cur = tx.execute("DELETE FROM active_claims WHERE claim_id = ?", (claim_id,))
            return cur.rowcount == 1

    def active_count(self, tenant_id: str) -> int:
        with open_distributed_db(self._db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM active_claims WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            return int(row[0]) if row is not None else 0


class OneShotMigrationPlan:
    """Zero-downtime two-step rolling migration coordinator backed by ExpandContractMigrator."""

    def __init__(self, conn: sqlite3.Connection, *, initial_v1_nodes: int = 2) -> None:
        self._migrator = ExpandContractMigrator(conn, initial_v1_nodes=initial_v1_nodes)

    def run_rolling_step(
        self,
        *,
        step: Literal["prepare", "finalize"],
        active_v1_writers: int,
        batch_size: int = 50,
    ) -> MigrationStatus:
        self._migrator.set_active_v1_nodes(active_v1_writers)
        if step == "prepare":
            self._migrator.expand()
            self._migrator.enable_dual_write()
            self._migrator.backfill_chunk(batch_size)
            return self._migrator.status()

        self._migrator.expand()
        self._migrator.enable_dual_write()
        if active_v1_writers == 0:
            while self._migrator.status().unbackfilled_count > 0:
                self._migrator.backfill_chunk(batch_size)
        return self._migrator.contract()
