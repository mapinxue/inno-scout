from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from inno_scout.config import PatrolConfig
from inno_scout.runners.models import RunnerRecord, RunnerTaskRecord, RunnerTaskStatus


def _sha256_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class RunnerStore:
    """SQLite 存储：远程 Target Runner 注册表与任务派发队列。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runners (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    token_hash TEXT UNIQUE NOT NULL,
                    hostname TEXT NOT NULL DEFAULT '',
                    version TEXT NOT NULL DEFAULT '',
                    capabilities_json TEXT NOT NULL DEFAULT '[]',
                    last_seen_at TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runner_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    runner_id INTEGER NOT NULL,
                    patrol_config_json TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    notify_on_ok INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    created_at TEXT NOT NULL,
                    claimed_at TEXT,
                    completed_at TEXT
                )
                """
            )

    @staticmethod
    def _row_to_runner(row: sqlite3.Row) -> RunnerRecord:
        return RunnerRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            description=str(row["description"] or ""),
            hostname=str(row["hostname"] or ""),
            version=str(row["version"] or ""),
            capabilities=json.loads(row["capabilities_json"] or "[]"),
            last_seen_at=datetime.fromisoformat(row["last_seen_at"]) if row["last_seen_at"] else None,
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> RunnerTaskRecord:
        return RunnerTaskRecord(
            id=int(row["id"]),
            project_id=int(row["project_id"]),
            runner_id=int(row["runner_id"]),
            patrol_config=PatrolConfig.model_validate_json(row["patrol_config_json"]),
            dry_run=bool(row["dry_run"]),
            notify_on_ok=bool(row["notify_on_ok"]),
            status=RunnerTaskStatus(row["status"]),
            error=row["error"],
            created_at=datetime.fromisoformat(row["created_at"]),
            claimed_at=datetime.fromisoformat(row["claimed_at"]) if row["claimed_at"] else None,
            completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
        )

    def create_runner(self, *, name: str, description: str = "") -> tuple[RunnerRecord, str]:
        raw_token = f"isr_{secrets.token_urlsafe(28)}"
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO runners (name, description, token_hash, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (name.strip(), description.strip(), _sha256_token(raw_token), now_iso),
            )
            runner_id = int(cursor.lastrowid or 0)
            row = conn.execute("SELECT * FROM runners WHERE id = ?", (runner_id,)).fetchone()
        return self._row_to_runner(row), raw_token

    def list_runners(self) -> list[RunnerRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM runners ORDER BY id DESC").fetchall()
        return [self._row_to_runner(r) for r in rows]

    def get_runner(self, runner_id: int) -> RunnerRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runners WHERE id = ?", (runner_id,)).fetchone()
        return self._row_to_runner(row) if row else None

    def authenticate_runner(self, raw_token: str) -> RunnerRecord | None:
        if not raw_token:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM runners WHERE token_hash = ?",
                (_sha256_token(raw_token.strip()),),
            ).fetchone()
        return self._row_to_runner(row) if row else None

    def delete_runner(self, runner_id: int) -> bool:
        with self._connect() as conn:
            conn.execute("UPDATE projects SET runner_id = NULL WHERE runner_id = ?", (runner_id,))
            conn.execute("DELETE FROM runner_tasks WHERE runner_id = ?", (runner_id,))
            cur = conn.execute("DELETE FROM runners WHERE id = ?", (runner_id,))
            return cur.rowcount > 0

    def record_heartbeat(
        self,
        runner_id: int,
        *,
        hostname: str = "",
        version: str = "",
        capabilities: list[str] | None = None,
    ) -> RunnerRecord | None:
        now_iso = datetime.now(UTC).isoformat()
        caps_json = json.dumps(capabilities or [], ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runners
                SET hostname = ?, version = ?, capabilities_json = ?, last_seen_at = ?
                WHERE id = ?
                """,
                (hostname.strip(), version.strip(), caps_json, now_iso, runner_id),
            )
            row = conn.execute("SELECT * FROM runners WHERE id = ?", (runner_id,)).fetchone()
        return self._row_to_runner(row) if row else None

    def has_inflight_task(self, project_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id FROM runner_tasks
                WHERE project_id = ? AND status IN ('pending', 'running')
                LIMIT 1
                """,
                (project_id,),
            ).fetchone()
        return row is not None

    def enqueue_task(
        self,
        *,
        project_id: int,
        runner_id: int,
        patrol_config: PatrolConfig,
        dry_run: bool = False,
        notify_on_ok: bool = False,
    ) -> RunnerTaskRecord:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO runner_tasks (
                    project_id, runner_id, patrol_config_json,
                    dry_run, notify_on_ok, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    runner_id,
                    patrol_config.model_dump_json(),
                    int(dry_run),
                    int(notify_on_ok),
                    RunnerTaskStatus.PENDING.value,
                    now_iso,
                ),
            )
            task_id = int(cursor.lastrowid or 0)
            row = conn.execute("SELECT * FROM runner_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_task(row)

    def claim_pending_tasks(self, runner_id: int, limit: int = 5) -> list[RunnerTaskRecord]:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM runner_tasks
                WHERE runner_id = ? AND status = 'pending'
                ORDER BY id ASC
                LIMIT ?
                """,
                (runner_id, limit),
            ).fetchall()
            claimed: list[RunnerTaskRecord] = []
            for row in rows:
                conn.execute(
                    """
                    UPDATE runner_tasks
                    SET status = 'running', claimed_at = ?
                    WHERE id = ? AND status = 'pending'
                    """,
                    (now_iso, row["id"]),
                )
                updated = conn.execute(
                    "SELECT * FROM runner_tasks WHERE id = ?",
                    (row["id"],),
                ).fetchone()
                if updated is not None:
                    claimed.append(self._row_to_task(updated))
        return claimed

    def get_task(self, task_id: int) -> RunnerTaskRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runner_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    def complete_task(
        self,
        task_id: int,
        *,
        status: RunnerTaskStatus = RunnerTaskStatus.COMPLETED,
        error: str | None = None,
    ) -> None:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runner_tasks
                SET status = ?, error = ?, completed_at = ?
                WHERE id = ?
                """,
                (status.value, error, now_iso, task_id),
            )
