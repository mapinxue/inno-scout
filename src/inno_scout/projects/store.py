from __future__ import annotations

import json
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
                    runtime_engine, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    role.strip() or "ops_patrol",
                    goal.strip(),
                    ProjectStatus.DRAFT.value,
                    mounts_json,
                    plugin_mounts_json,
                    runtime_engine.strip() or "builtin",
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
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects
                SET name = ?, goal = ?, knowledge_mounts_json = ?, plugin_mounts_json = ?,
                    runtime_engine = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_goal,
                    json.dumps(new_mounts, ensure_ascii=False),
                    json.dumps(new_plugin_mounts, ensure_ascii=False),
                    new_engine,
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
    ) -> ProjectRecord | None:
        return self.update_basic(
            project_id,
            name=name,
            goal=goal,
            knowledge_mounts=knowledge_mounts,
            plugin_mounts=plugin_mounts,
            runtime_engine=runtime_engine,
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

    def list_due_active_projects(self) -> list[ProjectRecord]:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM projects
                WHERE status = ?
                  AND plan_json IS NOT NULL
                  AND (next_run_at IS NULL OR next_run_at <= ?)
                ORDER BY id ASC
                """,
                (ProjectStatus.ACTIVE.value, now_iso),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]
