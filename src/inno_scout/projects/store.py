from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from inno_scout.projects.models import (
    IntakeField,
    NotificationConfig,
    ProjectPlan,
    ProjectRecord,
    ProjectStatus,
)


class ProjectStore:
    """SQLite 多项目持久化存储。"""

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
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'ops_patrol',
                    goal TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'draft',
                    intake_questions_json TEXT NOT NULL DEFAULT '[]',
                    intake_answers_json TEXT NOT NULL DEFAULT '{}',
                    plan_json TEXT,
                    notification_json TEXT NOT NULL DEFAULT '{}',
                    knowledge_mounts_json TEXT NOT NULL DEFAULT '[]',
                    plugin_mounts_json TEXT NOT NULL DEFAULT '[]',
                    runtime_engine TEXT NOT NULL DEFAULT 'builtin',
                    execution_mode TEXT NOT NULL DEFAULT 'patrol',
                    standby_api_key_hash TEXT NOT NULL DEFAULT '',
                    standby_api_key_prefix TEXT NOT NULL DEFAULT '',
                    runner_id INTEGER,
                    last_run_at TEXT,
                    next_run_at TEXT,
                    last_severity TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(projects)").fetchall()
            }
            if "runner_id" not in existing_cols:
                conn.execute("ALTER TABLE projects ADD COLUMN runner_id INTEGER")
            if "knowledge_mounts_json" not in existing_cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN knowledge_mounts_json TEXT NOT NULL DEFAULT '[]'"
                )
            if "runtime_engine" not in existing_cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN runtime_engine TEXT NOT NULL DEFAULT 'builtin'"
                )
            if "plugin_mounts_json" not in existing_cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN plugin_mounts_json TEXT NOT NULL DEFAULT '[]'"
                )
            if "execution_mode" not in existing_cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'patrol'"
                )
            if "standby_api_key_hash" not in existing_cols:
                conn.execute(
                    "ALTER TABLE projects "
                    "ADD COLUMN standby_api_key_hash TEXT NOT NULL DEFAULT ''"
                )
            if "standby_api_key_prefix" not in existing_cols:
                conn.execute(
                    "ALTER TABLE projects "
                    "ADD COLUMN standby_api_key_prefix TEXT NOT NULL DEFAULT ''"
                )

    @staticmethod
    def _normalize_execution_mode(mode: str | None) -> str:
        clean = (mode or "").strip().lower()
        if clean == "standby":
            return "standby"
        return "patrol"

    # --- standby API key helpers ---

    @staticmethod
    def generate_standby_key() -> tuple[str, str, str]:
        """生成守候调用密钥：返回 (raw_key, sha256_hash, display_prefix)。"""
        raw_key = "isk_" + secrets.token_hex(24)
        key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        prefix = raw_key[:12] + "..."
        return raw_key, key_hash, prefix

    def rotate_standby_key(self, project_id: int) -> tuple[ProjectRecord, str]:
        """为项目轮换守候调用密钥（旧密钥立即失效），返回 (updated_project, 明文密钥)。"""
        current = self.get(project_id)
        if current is None:
            raise KeyError(f"project not found: {project_id}")
        raw_key, key_hash, prefix = self.generate_standby_key()
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET standby_api_key_hash = ?, standby_api_key_prefix = ?, updated_at = ?
                WHERE id = ?
                """,
                (key_hash, prefix, now_iso, project_id),
            )
        updated = self.get(project_id)
        assert updated is not None
        return updated, raw_key

    def verify_standby_key(self, project_id: int, raw_key: str) -> ProjectRecord | None:
        """校验守候调用密钥：仅当项目存在、处于 standby 模式且哈希匹配时返回项目。"""
        token = (raw_key or "").strip()
        if not token:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            return None
        if str(row["execution_mode"] or "patrol") != "standby":
            return None
        stored_hash = str(row["standby_api_key_hash"] or "")
        if not stored_hash:
            return None
        provided_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(provided_hash, stored_hash):
            return None
        return self._row_to_record(row)

    @staticmethod
    def _clean_mounts(mounts: list[str] | None) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for mount in mounts or []:
            clean = str(mount).strip()
            if clean and clean not in seen:
                seen.add(clean)
                result.append(clean)
        return result

    @staticmethod
    def _clean_plugin_mounts(mounts: list[int] | None) -> list[int]:
        result: list[int] = []
        seen: set[int] = set()
        for mount in mounts or []:
            try:
                clean = int(mount)
            except (TypeError, ValueError):
                continue
            if clean not in seen:
                seen.add(clean)
                result.append(clean)
        return result

    @staticmethod
    def _parse_plugin_mounts(raw: Any) -> list[int]:
        if isinstance(raw, list):
            return ProjectStore._clean_plugin_mounts(raw)  # type: ignore[arg-type]
        return []

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ProjectRecord:
        questions_raw = json.loads(row["intake_questions_json"] or "[]")
        answers_raw = json.loads(row["intake_answers_json"] or "{}")
        plan_raw = json.loads(row["plan_json"]) if row["plan_json"] else None
        notif_raw = json.loads(row["notification_json"] or "{}")
        mounts_raw = json.loads(row["knowledge_mounts_json"] or "[]")
        plugin_mounts_raw = json.loads(row["plugin_mounts_json"] or "[]")

        return ProjectRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            role=str(row["role"]),
            goal=str(row["goal"]),
            status=ProjectStatus(row["status"]),
            intake_questions=[IntakeField.model_validate(q) for q in questions_raw],
            intake_answers=answers_raw,
            plan=ProjectPlan.model_validate(plan_raw) if plan_raw else None,
            notification=NotificationConfig.model_validate(notif_raw),
            knowledge_mounts=[str(m) for m in mounts_raw] if isinstance(mounts_raw, list) else [],
            plugin_mounts=ProjectStore._parse_plugin_mounts(plugin_mounts_raw),
            runtime_engine=str(row["runtime_engine"] or "builtin"),
            execution_mode=ProjectStore._normalize_execution_mode(  # type: ignore[arg-type]
                str(row["execution_mode"] or "patrol")
            ),
            standby_api_key_prefix=str(row["standby_api_key_prefix"] or ""),
            runner_id=int(row["runner_id"]) if row["runner_id"] is not None else None,
            last_run_at=datetime.fromisoformat(row["last_run_at"]) if row["last_run_at"] else None,
            next_run_at=datetime.fromisoformat(row["next_run_at"]) if row["next_run_at"] else None,
            last_severity=row["last_severity"],
            last_error=row["last_error"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def create(
        self,
        *,
        name: str,
        role: str = "ops_patrol",
        goal: str = "",
        knowledge_mounts: list[str] | None = None,
        plugin_mounts: list[int] | None = None,
        runtime_engine: str = "builtin",
        execution_mode: str = "patrol",
    ) -> ProjectRecord:
        now_iso = datetime.now(UTC).isoformat()
        mounts_json = json.dumps(self._clean_mounts(knowledge_mounts), ensure_ascii=False)
        plugin_mounts_json = json.dumps(
            self._clean_plugin_mounts(plugin_mounts), ensure_ascii=False
        )
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO projects (
                    name, role, goal, status, knowledge_mounts_json, plugin_mounts_json,
                    runtime_engine, execution_mode, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    role.strip() or "ops_patrol",
                    goal.strip(),
                    ProjectStatus.DRAFT.value,
                    mounts_json,
                    plugin_mounts_json,
                    runtime_engine.strip() or "builtin",
                    self._normalize_execution_mode(execution_mode),
                    now_iso,
                    now_iso,
                ),
            )
            project_id = int(cursor.lastrowid or 0)
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return self._row_to_record(row)

    def list_all(self) -> list[ProjectRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
        return [self._row_to_record(r) for r in rows]

    def get(self, project_id: int) -> ProjectRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return self._row_to_record(row) if row else None

    def delete(self, project_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    def update_basic(
        self,
        project_id: int,
        *,
        name: str | None = None,
        goal: str | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_mounts: list[int] | None = None,
        runtime_engine: str | None = None,
        execution_mode: str | None = None,
    ) -> ProjectRecord | None:
        current = self.get(project_id)
        if current is None:
            return None
        new_name = name.strip() if name is not None else current.name
        new_goal = goal.strip() if goal is not None else current.goal
        new_mounts = (
            self._clean_mounts(knowledge_mounts)
            if knowledge_mounts is not None
            else current.knowledge_mounts
        )
        new_plugin_mounts = (
            self._clean_plugin_mounts(plugin_mounts)
            if plugin_mounts is not None
            else current.plugin_mounts
        )
        new_engine = (
            (runtime_engine.strip() or "builtin")
            if runtime_engine is not None
            else current.runtime_engine
        )
        new_execution_mode = (
            self._normalize_execution_mode(execution_mode)
            if execution_mode is not None
            else current.execution_mode
        )
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET name = ?, goal = ?, knowledge_mounts_json = ?, plugin_mounts_json = ?,
                    runtime_engine = ?, execution_mode = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_goal,
                    json.dumps(new_mounts, ensure_ascii=False),
                    json.dumps(new_plugin_mounts, ensure_ascii=False),
                    new_engine,
                    new_execution_mode,
                    now_iso,
                    project_id,
                ),
            )
        return self.get(project_id)

    def update_project(
        self,
        project_id: int,
        *,
        name: str | None = None,
        goal: str | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_mounts: list[int] | None = None,
        runtime_engine: str | None = None,
        execution_mode: str | None = None,
    ) -> ProjectRecord | None:
        return self.update_basic(
            project_id,
            name=name,
            goal=goal,
            knowledge_mounts=knowledge_mounts,
            plugin_mounts=plugin_mounts,
            runtime_engine=runtime_engine,
            execution_mode=execution_mode,
        )

    def save_intake_questions(
        self,
        project_id: int,
        *,
        goal: str,
        questions: list[IntakeField],
    ) -> ProjectRecord | None:
        now_iso = datetime.now(UTC).isoformat()
        q_json = json.dumps([q.model_dump(mode="json") for q in questions], ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET goal = ?, intake_questions_json = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (goal.strip(), q_json, ProjectStatus.INTAKE.value, now_iso, project_id),
            )
        return self.get(project_id)

    def save_plan(
        self,
        project_id: int,
        *,
        answers: dict[str, Any] | None,
        plan: ProjectPlan,
        notification: NotificationConfig | None = None,
        knowledge_mounts: list[str] | None = None,
        runner_id: int | None = None,
        update_runner: bool = False,
        keep_status: bool = False,
    ) -> ProjectRecord | None:
        current = self.get(project_id)
        if current is None:
            return None
        now_iso = datetime.now(UTC).isoformat()
        answers_json = json.dumps(
            answers if answers is not None else current.intake_answers,
            ensure_ascii=False,
        )
        plan_json = plan.model_dump_json()
        notif_json = (notification or current.notification).model_dump_json()
        mounts = (
            self._clean_mounts(knowledge_mounts)
            if knowledge_mounts is not None
            else current.knowledge_mounts
        )
        mounts_json = json.dumps(mounts, ensure_ascii=False)
        next_status = current.status.value if keep_status else ProjectStatus.PLANNING.value
        next_runner_id = runner_id if update_runner else current.runner_id

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET intake_answers_json = ?, plan_json = ?, notification_json = ?,
                    knowledge_mounts_json = ?, runner_id = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    answers_json,
                    plan_json,
                    notif_json,
                    mounts_json,
                    next_runner_id,
                    next_status,
                    now_iso,
                    project_id,
                ),
            )
        return self.get(project_id)

    def set_status(
        self,
        project_id: int,
        status: ProjectStatus,
        *,
        schedule_immediately: bool = False,
    ) -> ProjectRecord | None:
        now = datetime.now(UTC)
        next_run_iso = now.isoformat() if schedule_immediately else None
        with self._connect() as conn:
            if schedule_immediately:
                conn.execute(
                    "UPDATE projects SET status = ?, next_run_at = ?, updated_at = ? WHERE id = ?",
                    (status.value, next_run_iso, now.isoformat(), project_id),
                )
            else:
                conn.execute(
                    "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                    (status.value, now.isoformat(), project_id),
                )
        return self.get(project_id)

    def record_execution(
        self,
        project_id: int,
        *,
        interval_minutes: int,
        severity: str | None = None,
        error: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        next_run = now + timedelta(minutes=max(1, interval_minutes))
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET last_run_at = ?, next_run_at = ?,
                    last_severity = COALESCE(?, last_severity),
                    last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (now.isoformat(), next_run.isoformat(), severity, error, now.isoformat(), project_id),
            )

    def record_standby_invocation(
        self,
        project_id: int,
        *,
        error: str | None = None,
    ) -> None:
        """记录一次守候模式外部调用（仅更新 last_run_at，不改动周期巡查排期）。"""
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET last_run_at = ?, last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (now_iso, error, now_iso, project_id),
            )

    def list_due_projects(self) -> list[ProjectRecord]:
        """返回到期且处于 patrol 模式的活跃项目（standby 项目绝不参与周期巡查调度）。"""
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM projects
                WHERE status = ?
                  AND execution_mode = 'patrol'
                  AND plan_json IS NOT NULL
                  AND (next_run_at IS NULL OR next_run_at <= ?)
                ORDER BY id ASC
                """,
                (ProjectStatus.ACTIVE.value, now_iso),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def list_due_active_projects(self) -> list[ProjectRecord]:
        return self.list_due_projects()
