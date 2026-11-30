"""M15 Drill B (Spec-First AI Pair): DistributedQuotaCoordinator & OneShotMigrationPlan.

WARNING: This AI-generated coordinator and migration runner contain 2 severe production bugs:
  1. `DistributedQuotaCoordinator.try_claim_slot` performs a non-serialized read-then-write
     check (`SELECT COUNT(*)` followed by `INSERT`), allowing concurrent workers under
     `READ COMMITTED` / deferred transactions to exceed `max_active` (write skew).
  2. `OneShotMigrationPlan.run_rolling_step` drops `legacy_owner` during `"prepare"` while
     `v1` writers are still live, backfills the entire table in one unchunked `UPDATE`
     ignoring `batch_size`, and allows `"finalize"` while `active_v1_writers > 0`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from drill_a_core import MigrationStatus


class DistributedQuotaCoordinator:
    """Coordinates bounded active worker slots per tenant across multiple DB connections."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS quota_limits (
                    tenant_id TEXT PRIMARY KEY,
                    max_active INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS active_claims (
                    claim_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def configure_limit(self, tenant_id: str, max_active: int) -> None:
        if isinstance(max_active, bool) or max_active < 0:
            raise ValueError("max_active must be >= 0")
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        try:
            conn.execute(
                """
                INSERT INTO quota_limits (tenant_id, max_active) VALUES (?, ?)
                ON CONFLICT(tenant_id) DO UPDATE SET max_active = excluded.max_active
                """,
                (tenant_id, max_active),
            )
            conn.commit()
        finally:
            conn.close()

    def try_claim_slot(
        self,
        tenant_id: str,
        claim_id: str,
        *,
        after_read_hook: Callable[[], None] | None = None,
    ) -> bool:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        try:
            limit_row = conn.execute(
                "SELECT max_active FROM quota_limits WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if limit_row is None:
                raise KeyError(tenant_id)
            limit = int(limit_row[0])

            cur_row = conn.execute(
                "SELECT COUNT(*) FROM active_claims WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            current = int(cur_row[0]) if cur_row is not None else 0

            if after_read_hook is not None:
                after_read_hook()

            if current >= limit:
                return False

            conn.execute(
                "INSERT OR IGNORE INTO active_claims (claim_id, tenant_id) VALUES (?, ?)",
                (claim_id, tenant_id),
            )
            conn.commit()
            return True
        finally:
            conn.close()

    def release_slot(self, claim_id: str) -> bool:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        try:
            cur = conn.execute("DELETE FROM active_claims WHERE claim_id = ?", (claim_id,))
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()

    def active_count(self, tenant_id: str) -> int:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM active_claims WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            return int(row[0]) if row is not None else 0
        finally:
            conn.close()


class OneShotMigrationPlan:
    """Flawed migration orchestrator that breaks rolling v1 deployments."""

    def __init__(self, conn: sqlite3.Connection, *, initial_v1_nodes: int = 2) -> None:
        self._conn = conn
        self._active_v1 = initial_v1_nodes
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_records (
                record_id TEXT PRIMARY KEY,
                legacy_owner TEXT,
                title TEXT NOT NULL
            )
            """
        )

    def run_rolling_step(
        self,
        *,
        step: Literal["prepare", "finalize"],
        active_v1_writers: int,
        batch_size: int = 50,
    ) -> MigrationStatus:
        self._active_v1 = active_v1_writers
        if step == "prepare":
            self._conn.execute("ALTER TABLE task_records ADD COLUMN tenant_id TEXT")
            self._conn.execute("ALTER TABLE task_records ADD COLUMN principal_id TEXT")
            rows = self._conn.execute(
                "SELECT record_id, legacy_owner FROM task_records WHERE legacy_owner IS NOT NULL"
            ).fetchall()
            for raw_id, raw_owner in rows:
                tenant, principal = str(raw_owner).split(":", 1)
                self._conn.execute(
                    "UPDATE task_records SET tenant_id = ?, principal_id = ? WHERE record_id = ?",
                    (tenant, principal, str(raw_id)),
                )
            # Destructively drops legacy_owner during prepare while v1 writers are still active!
            self._conn.execute("ALTER TABLE task_records DROP COLUMN legacy_owner")
            return MigrationStatus(
                phase="contracted",
                unbackfilled_count=0,
                active_v1_nodes=active_v1_writers,
            )

        return MigrationStatus(
            phase="contracted",
            unbackfilled_count=0,
            active_v1_nodes=active_v1_writers,
        )
