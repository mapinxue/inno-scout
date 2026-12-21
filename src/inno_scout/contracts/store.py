from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inno_scout.contracts.models import (
    ReviewRecord,
    ReviewReport,
    ReviewStatus,
)


class ContractStore:
    """合同审查的 SQLite 持久化：审查记录 + 报告 JSON + 审计日志 + 文件制品。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.files_dir = self.db_path.parent / "contracts"
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS contract_reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER,
                    title TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'docx',
                    file_sha256 TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    runtime TEXT NOT NULL DEFAULT 'builtin',
                    knowledge_mounts_json TEXT NOT NULL DEFAULT '[]',
                    overall_risk TEXT,
                    summary TEXT NOT NULL DEFAULT '',
                    risks_count INTEGER NOT NULL DEFAULT 0,
                    high_count INTEGER NOT NULL DEFAULT 0,
                    medium_count INTEGER NOT NULL DEFAULT 0,
                    low_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    callback_url TEXT NOT NULL DEFAULT '',
                    duration_ms REAL NOT NULL DEFAULT 0,
                    cost_usd REAL,
                    report_json TEXT,
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS contract_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    review_id INTEGER NOT NULL,
                    event TEXT NOT NULL,
                    payload_json TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(contract_reviews)").fetchall()
            }
            if "knowledge_mounts_json" not in existing_cols:
                conn.execute(
                    "ALTER TABLE contract_reviews ADD COLUMN "
                    "knowledge_mounts_json TEXT NOT NULL DEFAULT '[]'"
                )

    # --- records ---

    def create_review(
        self,
        *,
        title: str,
        filename: str,
        source_type: str,
        file_sha256: str,
        runtime: str,
        project_id: int | None = None,
        callback_url: str = "",
        knowledge_mounts: list[str] | None = None,
    ) -> ReviewRecord:
        now = datetime.now(UTC)
        clean_mounts: list[str] = []
        for mount in knowledge_mounts or []:
            text = str(mount).strip()
            if text and text not in clean_mounts:
                clean_mounts.append(text)
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO contract_reviews (
                    project_id, title, filename, source_type, file_sha256,
                    status, runtime, knowledge_mounts_json, callback_url, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    title,
                    filename,
                    source_type,
                    file_sha256,
                    ReviewStatus.PENDING.value,
                    runtime,
                    json.dumps(clean_mounts, ensure_ascii=False),
                    callback_url,
                    now.isoformat(),
                ),
            )
            review_id = int(cursor.lastrowid or 0)
        record = self.get_review(review_id)
        if record is None:  # pragma: no cover - 不应发生
            raise RuntimeError("failed to create contract review record")
        return record

    def update_status(self, review_id: int, status: ReviewStatus, *, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE contract_reviews SET status = ?, error = ? WHERE id = ?",
                (status.value, error, review_id),
            )

    def fail_review(self, review_id: int, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE contract_reviews
                SET status = ?, error = ?, completed_at = ?
                WHERE id = ?
                """,
                (
                    ReviewStatus.FAILED.value,
                    error[:2000],
                    datetime.now(UTC).isoformat(),
                    review_id,
                ),
            )

    def save_report(self, report: ReviewReport) -> None:
        high = sum(1 for r in report.risks if r.severity.value == "high")
        medium = sum(1 for r in report.risks if r.severity.value == "medium")
        low = sum(1 for r in report.risks if r.severity.value == "low")
        completed_at = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE contract_reviews
                SET status = ?, overall_risk = ?, summary = ?, risks_count = ?,
                    high_count = ?, medium_count = ?, low_count = ?,
                    report_json = ?, duration_ms = ?, cost_usd = ?, completed_at = ?, error = NULL
                WHERE id = ?
                """,
                (
                    ReviewStatus.COMPLETED.value,
                    report.overall_risk.value,
                    report.summary,
                    len(report.risks),
                    high,
                    medium,
                    low,
                    report.model_dump_json(),
                    report.stats.duration_ms,
                    report.stats.cost_usd,
                    completed_at,
                    report.review_id,
                ),
            )

    def _row_to_record(self, row: sqlite3.Row) -> ReviewRecord:
        data: dict[str, Any] = dict(row)
        data.pop("report_json", None)
        mounts_raw = data.pop("knowledge_mounts_json", "[]")
        try:
            parsed_mounts = json.loads(mounts_raw or "[]")
        except (TypeError, json.JSONDecodeError):
            parsed_mounts = []
        data["knowledge_mounts"] = (
            [str(m) for m in parsed_mounts] if isinstance(parsed_mounts, list) else []
        )
        return ReviewRecord.model_validate(data)

    def get_review(self, review_id: int) -> ReviewRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM contract_reviews WHERE id = ?", (review_id,)).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_reviews(self, limit: int = 50) -> list[ReviewRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM contract_reviews ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_report(self, review_id: int) -> ReviewReport | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM contract_reviews WHERE id = ?", (review_id,)
            ).fetchone()
        if row is None or not row["report_json"]:
            return None
        return ReviewReport.model_validate_json(row["report_json"])

    def delete_review(self, review_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM contract_reviews WHERE id = ?", (review_id,))
            conn.execute("DELETE FROM contract_audit_log WHERE review_id = ?", (review_id,))
            deleted = cursor.rowcount > 0
        review_dir = self.review_dir(review_id)
        if review_dir.exists():
            shutil.rmtree(review_dir, ignore_errors=True)
        return deleted

    # --- audit ---

    def add_audit(self, review_id: int, event: str, payload: dict[str, Any] | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO contract_audit_log (review_id, event, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (
                    review_id,
                    event,
                    json.dumps(payload or {}, ensure_ascii=False),
                    datetime.now(UTC).isoformat(),
                ),
            )

    def list_audit(self, review_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, review_id, event, payload_json, created_at FROM contract_audit_log "
                "WHERE review_id = ? ORDER BY id ASC",
                (review_id,),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            items.append(
                {
                    "id": row["id"],
                    "review_id": row["review_id"],
                    "event": row["event"],
                    "payload": json.loads(row["payload_json"] or "{}"),
                    "created_at": row["created_at"],
                }
            )
        return items

    # --- files ---

    def review_dir(self, review_id: int) -> Path:
        return self.files_dir / f"review-{review_id:04d}"

    def save_original(self, review_id: int, filename: str, data: bytes) -> Path:
        directory = self.review_dir(review_id)
        directory.mkdir(parents=True, exist_ok=True)
        suffix = Path(filename or "").suffix.lower() or ".txt"
        path = directory / f"original{suffix}"
        path.write_bytes(data)
        return path

    def original_path(self, review_id: int) -> Path | None:
        directory = self.review_dir(review_id)
        if not directory.is_dir():
            return None
        for path in sorted(directory.glob("original.*")):
            return path
        return None

    def read_original(self, review_id: int) -> bytes | None:
        path = self.original_path(review_id)
        return path.read_bytes() if path is not None else None

    def write_artifact(self, review_id: int, name: str, data: bytes) -> Path:
        directory = self.review_dir(review_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_bytes(data)
        return path

    def read_artifact(self, review_id: int, name: str) -> bytes | None:
        path = self.review_dir(review_id) / name
        return path.read_bytes() if path.is_file() else None

    def write_artifact_json(self, review_id: int, name: str, payload: Any) -> Path:
        return self.write_artifact(
            review_id, name, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        )
