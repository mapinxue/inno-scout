from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from inno_scout.models import Finding, Observation, PatrolReport


class StateStore:
    """SQLite 状态存储：记录完整巡查历史 + 基于指纹的告警冷却去重。"""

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
                CREATE TABLE IF NOT EXISTS patrol_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patrol_name TEXT NOT NULL,
                    overall_severity TEXT NOT NULL,
                    findings_count INTEGER NOT NULL,
                    executive_summary TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    report_json TEXT,
                    observations_json TEXT
                )
                """
            )
            # 兼容旧表结构：按需补充新列
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(patrol_runs)").fetchall()
            }
            if "report_json" not in existing_cols:
                conn.execute("ALTER TABLE patrol_runs ADD COLUMN report_json TEXT")
            if "observations_json" not in existing_cols:
                conn.execute("ALTER TABLE patrol_runs ADD COLUMN observations_json TEXT")
            if "project_id" not in existing_cols:
                conn.execute("ALTER TABLE patrol_runs ADD COLUMN project_id INTEGER")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alert_history (
                    fingerprint TEXT PRIMARY KEY,
                    service TEXT NOT NULL,
                    title TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    last_notified_at TEXT NOT NULL
                )
                """
            )

    def record_run(
        self,
        report: PatrolReport,
        observations: list[Observation] | None = None,
        project_id: int | None = None,
    ) -> int:
        report_json = report.model_dump_json()
        observations_json = json.dumps(
            [o.model_dump(mode="json") for o in (observations or [])],
            ensure_ascii=False,
        )
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO patrol_runs (
                    patrol_name, overall_severity, findings_count, executive_summary,
                    created_at, report_json, observations_json, project_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.patrol_name,
                    report.overall_severity.value,
                    len(report.findings),
                    report.executive_summary,
                    report.generated_at.isoformat(),
                    report_json,
                    observations_json,
                    project_id,
                ),
            )
            return int(cursor.lastrowid or 0)

    def list_runs(self, limit: int = 20, project_id: int | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if project_id is not None:
                rows = conn.execute(
                    """
                    SELECT id, project_id, patrol_name, overall_severity, findings_count,
                           executive_summary, created_at
                    FROM patrol_runs
                    WHERE project_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (project_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, project_id, patrol_name, overall_severity, findings_count,
                           executive_summary, created_at
                    FROM patrol_runs
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM patrol_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return self._deserialize_run(row)

    def get_latest_run(self, project_id: int | None = None) -> dict[str, Any] | None:
        with self._connect() as conn:
            if project_id is not None:
                row = conn.execute(
                    "SELECT * FROM patrol_runs WHERE project_id = ? ORDER BY id DESC LIMIT 1",
                    (project_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM patrol_runs ORDER BY id DESC LIMIT 1"
                ).fetchone()
        if row is None:
            return None
        return self._deserialize_run(row)

    @staticmethod
    def _deserialize_run(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        report_raw = data.pop("report_json", None)
        obs_raw = data.pop("observations_json", None)
        data["report"] = json.loads(report_raw) if report_raw else None
        data["observations"] = json.loads(obs_raw) if obs_raw else []
        return data

    def filter_alertable_findings(
        self,
        findings: list[Finding],
        cooldown_minutes: int,
    ) -> list[Finding]:
        """过滤掉仍在冷却窗口内的重复告警，避免刷屏。"""
        now = datetime.now(UTC)
        cutoff = now - timedelta(minutes=cooldown_minutes)
        alertable: list[Finding] = []

        with self._connect() as conn:
            for finding in findings:
                fp = finding.fingerprint()
                row = conn.execute(
                    "SELECT last_notified_at FROM alert_history WHERE fingerprint = ?",
                    (fp,),
                ).fetchone()
                if row is None:
                    alertable.append(finding)
                    continue
                last_notified = datetime.fromisoformat(row["last_notified_at"])
                if last_notified <= cutoff:
                    alertable.append(finding)

        return alertable

    def mark_notified(self, findings: list[Finding]) -> None:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            for finding in findings:
                conn.execute(
                    """
                    INSERT INTO alert_history (
                        fingerprint, service, title, severity, last_notified_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(fingerprint) DO UPDATE SET
                        severity = excluded.severity,
                        last_notified_at = excluded.last_notified_at
                    """,
                    (
                        finding.fingerprint(),
                        finding.service,
                        finding.title,
                        finding.severity.value,
                        now_iso,
                    ),
                )
