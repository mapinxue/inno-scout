from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import secrets
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

from inno_scout.ai import ModelConfigStore, build_chat_model
from inno_scout.config import AppSettings
from inno_scout.engines import CLI_ENGINE_KINDS, create_cli_engine
from inno_scout.knowledge import KnowledgeExtractor, KnowledgeStore, convert_to_original_markdown
from inno_scout.knowledge.tools import register_knowledge_tools
from inno_scout.plugins import PluginStore
from inno_scout.plugins.skills import (
    build_plugin_skill_manifest,
    materialize_mounted_skills,
    register_plugin_skill_tools,
    resolve_mounted_plugins,
)
from inno_scout.projects.models import ProjectRecord

SessionStatus = Literal["queued", "running", "completed", "failed"]

VALID_SESSION_ENGINES: tuple[str, ...] = ("builtin", *CLI_ENGINE_KINDS)

# 单次工具读取输入文件的最大字符数（避免超大文档撑爆上下文）
_MAX_INPUT_CHARS = 200_000


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class SessionFileInfo(BaseModel):
    """会话输入文件或产出附件的元信息。"""

    filename: str
    content_type: str = "application/octet-stream"
    size_bytes: int = 0
    sha256: str = ""
    download_url: str = ""


class SessionMessage(BaseModel):
    """会话历史中的一条消息（用户或 Agent）。"""

    role: Literal["user", "assistant"]
    text: str
    files: list[str] = Field(default_factory=list)
    created_at: str


class SessionRecord(BaseModel):
    """一个持久化的守候模式会话（多轮输入 / 输出 / 附件）。"""

    session_id: str
    project_id: int
    status: SessionStatus = "queued"
    engine_used: str = ""
    input_text: str = ""
    input_files: list[SessionFileInfo] = Field(default_factory=list)
    output_text: str = ""
    summary: str = ""
    artifacts: list[SessionFileInfo] = Field(default_factory=list)
    messages: list[SessionMessage] = Field(default_factory=list)
    mounted_knowledge: list[str] = Field(default_factory=list)
    mounted_plugins: list[str] = Field(default_factory=list)
    duration_ms: int = 0
    error: str = ""
    created_at: str = ""
    updated_at: str = ""
    completed_at: str | None = None


_SAFE_FILENAME_RE = re.compile(r"[^\w.\-]+", re.UNICODE)


def _safe_filename(name: str) -> str:
    """清洗用户提交的文件名：去掉目录分量，拒绝隐藏文件 / 穿越 / 空名。"""
    raw = str(name or "")
    if "\x00" in raw:
        raise ValueError("文件名包含非法字符")
    # 去掉可能混入的目录分量（兼容 Windows 反斜杠）
    basename = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not basename or basename in {".", ".."}:
        raise ValueError("文件名不能为空或包含非法路径")
    if basename.startswith("."):
        raise ValueError("文件名不能以 . 开头")
    cleaned = _SAFE_FILENAME_RE.sub("_", basename).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("文件名不合法")
    return cleaned[:200]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _guess_content_type(filename: str, fallback: str = "") -> str:
    if fallback.strip():
        return fallback.strip()
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


class SessionStore:
    """守候模式会话的 SQLite 持久化 + 工作区文件管理。"""

    def __init__(self, db_path: Path, data_root: Path | None = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.data_root = Path(data_root) if data_root is not None else self.db_path.parent
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS project_sessions (
                    session_id TEXT PRIMARY KEY,
                    project_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    engine_used TEXT NOT NULL DEFAULT '',
                    input_text TEXT NOT NULL DEFAULT '',
                    input_files_json TEXT NOT NULL DEFAULT '[]',
                    output_text TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    artifacts_json TEXT NOT NULL DEFAULT '[]',
                    messages_json TEXT NOT NULL DEFAULT '[]',
                    mounted_knowledge_json TEXT NOT NULL DEFAULT '[]',
                    mounted_plugins_json TEXT NOT NULL DEFAULT '[]',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_project_sessions_project "
                "ON project_sessions (project_id, created_at)"
            )

    # --- workspace paths ---

    def workspace_dir(self, session_id: str) -> Path:
        return self.data_root / "sessions" / session_id

    def inputs_dir(self, session_id: str) -> Path:
        return self.workspace_dir(session_id) / "inputs"

    def outputs_dir(self, session_id: str) -> Path:
        return self.workspace_dir(session_id) / "outputs"

    def _ensure_workspace(self, session_id: str) -> tuple[Path, Path]:
        inputs = self.inputs_dir(session_id)
        outputs = self.outputs_dir(session_id)
        inputs.mkdir(parents=True, exist_ok=True)
        outputs.mkdir(parents=True, exist_ok=True)
        return inputs, outputs

    # --- serialization ---

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            session_id=str(row["session_id"]),
            project_id=int(row["project_id"]),
            status=row["status"],
            engine_used=str(row["engine_used"] or ""),
            input_text=str(row["input_text"] or ""),
            input_files=[
                SessionFileInfo.model_validate(item)
                for item in json.loads(row["input_files_json"] or "[]")
            ],
            output_text=str(row["output_text"] or ""),
            summary=str(row["summary"] or ""),
            artifacts=[
                SessionFileInfo.model_validate(item)
                for item in json.loads(row["artifacts_json"] or "[]")
            ],
            messages=[
                SessionMessage.model_validate(item)
                for item in json.loads(row["messages_json"] or "[]")
            ],
            mounted_knowledge=list(json.loads(row["mounted_knowledge_json"] or "[]")),
            mounted_plugins=list(json.loads(row["mounted_plugins_json"] or "[]")),
            duration_ms=int(row["duration_ms"] or 0),
            error=str(row["error"] or ""),
            created_at=str(row["created_at"] or ""),
            updated_at=str(row["updated_at"] or ""),
            completed_at=row["completed_at"],
        )

    def _get_raw(self, session_id: str) -> SessionRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM project_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def _save(self, record: SessionRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE project_sessions
                SET status = ?, engine_used = ?, input_text = ?, input_files_json = ?,
                    output_text = ?, summary = ?, artifacts_json = ?, messages_json = ?,
                    mounted_knowledge_json = ?, mounted_plugins_json = ?,
                    duration_ms = ?, error = ?, updated_at = ?, completed_at = ?
                WHERE session_id = ?
                """,
                (
                    record.status,
                    record.engine_used,
                    record.input_text,
                    json.dumps(
                        [f.model_dump(mode="json") for f in record.input_files],
                        ensure_ascii=False,
                    ),
                    record.output_text,
                    record.summary,
                    json.dumps(
                        [f.model_dump(mode="json") for f in record.artifacts],
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        [m.model_dump(mode="json") for m in record.messages],
                        ensure_ascii=False,
                    ),
                    json.dumps(record.mounted_knowledge, ensure_ascii=False),
                    json.dumps(record.mounted_plugins, ensure_ascii=False),
                    int(record.duration_ms),
                    record.error,
                    record.updated_at,
                    record.completed_at,
                    record.session_id,
                ),
            )

    # --- input files ---

    def _write_input_files(
        self,
        session_id: str,
        files: list[tuple[str, bytes, str]],
        existing: list[SessionFileInfo],
    ) -> list[SessionFileInfo]:
        inputs_dir, _ = self._ensure_workspace(session_id)
        result = list(existing)
        for raw_name, content, content_type in files or []:
            filename = _safe_filename(raw_name)
            data = content or b""
            (inputs_dir / filename).write_bytes(data)
            info = SessionFileInfo(
                filename=filename,
                content_type=_guess_content_type(filename, content_type),
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
            )
            result = [f for f in result if f.filename != filename]
            result.append(info)
        return result

    # --- public API ---

    def create_session(
        self,
        project_id: int,
        input_text: str,
        files: list[tuple[str, bytes, str]],
        engine_used: str = "",
    ) -> SessionRecord:
        session_id = "sess_" + secrets.token_hex(8)
        now = _now_iso()
        self._ensure_workspace(session_id)
        input_files = self._write_input_files(session_id, files, [])
        record = SessionRecord(
            session_id=session_id,
            project_id=project_id,
            status="queued",
            engine_used=engine_used,
            input_text=input_text,
            input_files=input_files,
            messages=[
                SessionMessage(
                    role="user",
                    text=input_text,
                    files=[f.filename for f in input_files],
                    created_at=now,
                )
            ],
            created_at=now,
            updated_at=now,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO project_sessions (
                    session_id, project_id, status, engine_used, input_text,
                    input_files_json, output_text, summary, artifacts_json,
                    messages_json, mounted_knowledge_json, mounted_plugins_json,
                    duration_ms, error, created_at, updated_at, completed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.project_id,
                    record.status,
                    record.engine_used,
                    record.input_text,
                    json.dumps(
                        [f.model_dump(mode="json") for f in record.input_files],
                        ensure_ascii=False,
                    ),
                    "",
                    "",
                    "[]",
                    json.dumps(
                        [m.model_dump(mode="json") for m in record.messages],
                        ensure_ascii=False,
                    ),
                    "[]",
                    "[]",
                    0,
                    "",
                    now,
                    now,
                    None,
                ),
            )
        return self.get_session(project_id, session_id) or record

    def append_user_turn(
        self,
        session_id: str,
        input_text: str,
        files: list[tuple[str, bytes, str]],
    ) -> SessionRecord:
        record = self._get_raw(session_id)
        if record is None:
            raise KeyError(f"session not found: {session_id}")
        now = _now_iso()
        input_files = self._write_input_files(session_id, files, record.input_files)
        new_files = [_safe_filename(name) for name, _, _ in files or []]
        record.input_text = input_text
        record.input_files = input_files
        record.status = "queued"
        record.error = ""
        record.updated_at = now
        record.messages.append(
            SessionMessage(
                role="user",
                text=input_text,
                files=new_files,
                created_at=now,
            )
        )
        self._save(record)
        return record

    def get_session(self, project_id: int, session_id: str) -> SessionRecord | None:
        record = self._get_raw(session_id)
        if record is None or record.project_id != int(project_id):
            return None
        return record

    def list_sessions(self, project_id: int, limit: int = 30) -> list[SessionRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM project_sessions
                WHERE project_id = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (int(project_id), max(1, int(limit))),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def update_status(self, session_id: str, status: SessionStatus, *, error: str = "") -> None:
        record = self._get_raw(session_id)
        if record is None:
            return
        now = _now_iso()
        record.status = status
        record.error = error
        record.updated_at = now
        self._save(record)

    def _scan_artifacts(self, project_id: int, session_id: str) -> list[SessionFileInfo]:
        outputs_dir = self.outputs_dir(session_id)
        if not outputs_dir.is_dir():
            return []
        artifacts: list[SessionFileInfo] = []
        for path in sorted(outputs_dir.iterdir(), key=lambda p: p.name):
            if not path.is_file() or path.name.startswith("."):
                continue
            artifacts.append(
                SessionFileInfo(
                    filename=path.name,
                    content_type=_guess_content_type(path.name),
                    size_bytes=path.stat().st_size,
                    sha256=_sha256_file(path),
                    download_url=(
                        f"/api/projects/{project_id}/sessions/{session_id}"
                        f"/artifacts/{quote(path.name)}"
                    ),
                )
            )
        return artifacts

    def complete_session(
        self,
        session_id: str,
        *,
        output_text: str,
        summary: str,
        engine_used: str,
        duration_ms: int,
        mounted_knowledge: list[str],
        mounted_plugins: list[str],
    ) -> SessionRecord:
        record = self._get_raw(session_id)
        if record is None:
            raise KeyError(f"session not found: {session_id}")
        now = _now_iso()
        artifacts = self._scan_artifacts(record.project_id, session_id)
        record.status = "completed"
        record.output_text = output_text
        record.summary = summary
        record.engine_used = engine_used
        record.duration_ms = int(duration_ms)
        record.mounted_knowledge = list(mounted_knowledge or [])
        record.mounted_plugins = list(mounted_plugins or [])
        record.artifacts = artifacts
        record.error = ""
        record.updated_at = now
        record.completed_at = now
        record.messages.append(
            SessionMessage(
                role="assistant",
                text=output_text,
                files=[a.filename for a in artifacts],
                created_at=now,
            )
        )
        self._save(record)
        return record

    def resolve_artifact_path(self, project_id: int, session_id: str, filename: str) -> Path:
        """严格校验并定位 outputs/ 内的附件路径。"""
        record = self.get_session(project_id, session_id)
        if record is None:
            raise FileNotFoundError("session not found")
        raw = str(filename or "")
        if not raw or "\x00" in raw or "\\" in raw or "/" in raw:
            raise ValueError("非法的附件文件名")
        if raw in {".", ".."} or raw.startswith("."):
            raise ValueError("非法的附件文件名")
        outputs_root = self.outputs_dir(session_id).resolve()
        candidate = (outputs_root / raw).resolve()
        if candidate.parent != outputs_root:
            raise ValueError("非法的附件路径")
        if not candidate.is_file():
            raise FileNotFoundError(f"artifact not found: {raw}")
        return candidate


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


SESSION_SYSTEM_PROMPT = """你是项目「守候模式」AI Agent，按照项目目标（Soul / Goal）处理调用方在会话中提交的文本与文件。
工作区说明：
- inputs/：调用方上传的全部输入文件（可读取文本 / Word / PDF / 表格等文档，请先查看清单再按需读取）；
- outputs/：交付附件目录，请把所有需要交给调用方的报告、文档、数据等文件写入这里；
- knowledge/INDEX.md：项目挂载知识库的轻量参考清单，可按需读取 knowledge/files/<path> 或 knowledge/ai/<path>；
- skills/INDEX.md：项目挂载插件技能清单，可按需读取 skills/<slug>/SKILL.md 并通过 skills/<slug>/run.py 执行。
当挂载了知识库或插件技能时，你只会看到轻量清单，请按需调用知识 / 插件工具或读取工作区文件，不要臆造其内容。
若需要产出文件，可使用 write_session_artifact 工具（或直接写入 outputs/ 目录）。
请直接给出清晰、可执行的文字结果，使用与调用方一致的语言回答。"""


def _compose_history_text(session: SessionRecord) -> str:
    lines: list[str] = []
    for msg in session.messages:
        speaker = "用户" if msg.role == "user" else "助手"
        files = f"（附件：{', '.join(msg.files)}）" if msg.files else ""
        lines.append(f"[{speaker}] {msg.text}{files}")
    return "\n\n".join(lines)


def _build_session_prompt(
    project: ProjectRecord,
    session: SessionRecord,
    *,
    knowledge_manifest: str = "",
    plugin_manifest: str = "",
    input_files: list[str] | None = None,
) -> str:
    last_user = next(
        (m for m in reversed(session.messages) if m.role == "user"),
        None,
    )
    current_text = (last_user.text if last_user else session.input_text) or ""
    current_files = list(last_user.files if last_user else [])
    sections = [f"项目名称：{project.name}"]
    if (project.goal or "").strip():
        sections.append(f"项目目标（Soul / Goal）：{project.goal.strip()}")
    if input_files:
        sections.append(
            "===== 工作区 inputs/ 文件清单 =====\n"
            + "\n".join(f"- inputs/{name}" for name in input_files)
        )
    if current_files:
        sections.append("===== 本轮上传文件 =====\n" + "\n".join(f"- {f}" for f in current_files))
    if session.messages:
        sections.append(f"===== 会话历史 =====\n{_compose_history_text(session)}")
    sections.append(f"===== 本轮用户输入 =====\n{current_text.strip()}")
    if knowledge_manifest.strip():
        sections.append(
            "===== 项目挂载知识库参考清单（仅路径 / 标题 / 简介；"
            "可按需调用知识工具或读取工作区 knowledge/INDEX.md）=====\n"
            f"{knowledge_manifest.strip()}"
        )
    if plugin_manifest.strip():
        sections.append(
            "===== 项目挂载插件技能参考清单（可按需调用插件工具或读取工作区 skills/INDEX.md）=====\n"
            f"{plugin_manifest.strip()}"
        )
    sections.append(
        "===== 输出要求 =====\n"
        "请在回复中给出最终文字结论；如需交付附件，请将文件写入工作区 outputs/ 目录"
        "（builtin 引擎可使用 write_session_artifact 工具）。"
    )
    return "\n\n".join(sections)


def _list_input_filenames(inputs_dir: Path) -> list[str]:
    if not inputs_dir.is_dir():
        return []
    return sorted(p.name for p in inputs_dir.iterdir() if p.is_file())


def _read_input_text_file(path: Path, settings: AppSettings, *, mock_ai: bool) -> str:
    raw = path.read_bytes()
    try:
        extractor = KnowledgeExtractor(settings, mock_ai=mock_ai)
        text = extractor.extract_text(path.name, raw_bytes=raw)
        if text:
            return text
    except Exception:  # noqa: BLE001 - 回退到无损转换 / 纯文本解码
        pass
    try:
        _, markdown = convert_to_original_markdown(path.name, raw, None)
        if markdown:
            return markdown
    except Exception:  # noqa: BLE001
        pass
    return raw.decode("utf-8", errors="replace")


def _resolve_input_path(inputs_dir: Path, filename: str) -> Path:
    raw = str(filename or "")
    if not raw or "\x00" in raw or "\\" in raw or "/" in raw or raw.startswith("."):
        raise ValueError("非法的输入文件名")
    root = inputs_dir.resolve()
    candidate = (root / raw).resolve()
    if candidate.parent != root:
        raise ValueError("非法的输入文件路径")
    if not candidate.is_file():
        raise FileNotFoundError(f"input file not found: {raw}")
    return candidate


class _SessionDeps:
    def __init__(
        self,
        *,
        settings: AppSettings,
        mock_ai: bool,
        inputs_dir: Path,
        outputs_dir: Path,
        knowledge_store: KnowledgeStore | None,
        knowledge_mounts: list[str],
        plugin_store: PluginStore | None,
        plugin_mounts: list[int],
    ) -> None:
        self.settings = settings
        self.mock_ai = mock_ai
        self.inputs_dir = inputs_dir
        self.outputs_dir = outputs_dir
        self.knowledge_store = knowledge_store
        self.knowledge_mounts = knowledge_mounts
        self.plugin_store = plugin_store
        self.plugin_mounts = plugin_mounts


def _register_session_io_tools(agent: Agent[Any, Any]) -> None:
    """注册 3 个会话 I/O 工具：列输入文件 / 读输入文件 / 写输出附件。"""

    @agent.tool
    def list_session_inputs(ctx: RunContext[_SessionDeps]) -> list[dict[str, Any]]:
        """列出调用方在本会话工作区 inputs/ 中上传的全部文件（文件名与大小）。"""
        deps: _SessionDeps = ctx.deps
        if not deps.inputs_dir.is_dir():
            return []
        return [
            {"filename": p.name, "size_bytes": p.stat().st_size}
            for p in sorted(deps.inputs_dir.iterdir(), key=lambda x: x.name)
            if p.is_file()
        ]

    @agent.tool
    def read_session_input(ctx: RunContext[_SessionDeps], filename: str) -> dict[str, Any]:
        """读取 inputs/ 中某个输入文件的文本内容（支持 txt/md/csv/json/Word/PDF/Excel/PPT）。"""
        deps: _SessionDeps = ctx.deps
        try:
            path = _resolve_input_path(deps.inputs_dir, filename)
            text = _read_input_text_file(path, deps.settings, mock_ai=deps.mock_ai)
        except Exception as exc:  # noqa: BLE001 - 错误原样回传模型
            return {"error": str(exc), "filename": filename}
        truncated = len(text) > _MAX_INPUT_CHARS
        return {
            "filename": path.name,
            "content": text[:_MAX_INPUT_CHARS],
            "truncated": truncated,
        }

    @agent.tool
    def write_session_artifact(
        ctx: RunContext[_SessionDeps], filename: str, content: str
    ) -> dict[str, Any]:
        """把交付文件写入工作区 outputs/ 目录，调用方可通过附件下载接口获取。"""
        deps: _SessionDeps = ctx.deps
        try:
            safe_name = _safe_filename(filename)
            deps.outputs_dir.mkdir(parents=True, exist_ok=True)
            target = (deps.outputs_dir / safe_name).resolve()
            if target.parent != deps.outputs_dir.resolve():
                raise ValueError("非法的输出路径")
            data = (content or "").encode("utf-8")
            target.write_bytes(data)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc), "filename": filename}
        return {
            "ok": True,
            "filename": safe_name,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }


async def _run_builtin_session(
    settings: AppSettings,
    model_cfg: Any,
    project: ProjectRecord,
    session: SessionRecord,
    deps: _SessionDeps,
    *,
    knowledge_manifest: str,
    plugin_manifest: str,
    input_files: list[str],
    timeout_seconds: float,
) -> str:
    agent: Agent[Any, str] = Agent(
        model=build_chat_model(
            api_key=model_cfg.openai_api_key,
            base_url=model_cfg.openai_base_url,
            model=model_cfg.openai_model,
            timeout_seconds=timeout_seconds,
        ),
        deps_type=_SessionDeps,
        output_type=str,
        instructions=SESSION_SYSTEM_PROMPT,
        retries=1,
        model_settings={"temperature": 0.1},
    )
    register_knowledge_tools(agent)
    register_plugin_skill_tools(
        agent,
        get_store=lambda ctx: ctx.deps.plugin_store,
        get_mounts=lambda ctx: ctx.deps.plugin_mounts,
    )
    _register_session_io_tools(agent)
    prompt = _build_session_prompt(
        project,
        session,
        knowledge_manifest=knowledge_manifest,
        plugin_manifest=plugin_manifest,
        input_files=input_files,
    )
    result = await agent.run(prompt, deps=deps)
    return str(result.output or "").strip()


def _cli_model_name(settings: AppSettings, engine: str) -> str:
    if engine == "codex":
        return settings.codex_model.strip()
    if engine == "claude_code":
        return settings.claude_model.strip()
    return ""


async def _run_cli_session(
    settings: AppSettings,
    model_cfg: Any,
    project: ProjectRecord,
    session: SessionRecord,
    engine: str,
    workspace: Path,
    *,
    knowledge_manifest: str,
    plugin_manifest: str,
    input_files: list[str],
) -> str:
    if engine == "codex":
        base_url = model_cfg.openai_base_url
        api_key = model_cfg.openai_api_key
        wire_api = model_cfg.codex_wire_api
    else:
        base_url = model_cfg.anthropic_base_url
        api_key = model_cfg.effective_anthropic_token
        wire_api = "responses"
    cli_engine = create_cli_engine(
        engine,
        model=_cli_model_name(settings, engine),
        timeout_seconds=settings.engine_timeout_seconds,
        base_url=base_url,
        api_key=api_key,
        wire_api=wire_api,
    )
    prompt = _build_session_prompt(
        project,
        session,
        knowledge_manifest=knowledge_manifest,
        plugin_manifest=plugin_manifest,
        input_files=input_files,
    )
    result = await cli_engine.run(prompt=prompt, workspace=workspace)
    if not result.ok:
        raise RuntimeError(result.error or f"{engine} 引擎执行失败")
    return (result.raw_text or result.final_message or "").strip()


def _write_mock_result(
    project: ProjectRecord,
    session: SessionRecord,
    engine: str,
    outputs_dir: Path,
    input_files: list[str],
) -> tuple[str, str]:
    """离线 / MOCK 模式：生成可下载的 outputs/result.md 并返回 (output_text, summary)。"""
    outputs_dir.mkdir(parents=True, exist_ok=True)
    goal = project.goal.strip() or "（未设置项目目标）"
    last_user = next((m for m in reversed(session.messages) if m.role == "user"), None)
    current_text = (last_user.text if last_user else session.input_text) or ""
    file_lines = "\n".join(f"- inputs/{name}" for name in input_files) or "- （无输入文件）"
    markdown = (
        f"# {project.name} · 守候会话处理结果\n\n"
        f"- 会话：`{session.session_id}`\n"
        f"- 引擎：`{engine}`（MOCK 模式，未调用真实模型）\n"
        f"- 项目目标：{goal}\n\n"
        f"## 本轮输入\n\n{current_text.strip() or '（空）'}\n\n"
        f"## 输入文件\n\n{file_lines}\n\n"
        f"## 说明\n\n"
        "当前处于 MOCK_AI 模式或未配置模型 API Key，已生成模拟交付文档 `outputs/result.md`，"
        "用于验证会话 I/O 与附件下载链路。\n"
    )
    (outputs_dir / "result.md").write_text(markdown, encoding="utf-8")
    summary = (
        f"[守候模拟] 项目「{project.name}」已处理会话请求"
        f"（引擎 {engine}，MOCK 模式未调用真实模型）"
    )
    output_text = (
        f"{summary}\n\n"
        f"输入：{current_text.strip()}\n"
        f"输入文件：{', '.join(input_files) if input_files else '无'}\n"
        "产出附件：result.md"
    )
    return output_text, summary


async def execute_session_turn(
    settings: AppSettings,
    project: ProjectRecord,
    session: SessionRecord,
    session_store: SessionStore,
    *,
    knowledge_store: KnowledgeStore | None = None,
    plugin_store: PluginStore | None = None,
    mock_ai: bool = False,
) -> SessionRecord:
    """执行会话的一轮：准备 workspace -> 调用引擎 -> 扫描 outputs 并完成会话。"""
    started = time.perf_counter()
    engine = (project.runtime_engine or "builtin").strip() or "builtin"
    if engine not in VALID_SESSION_ENGINES:
        session_store.update_status(session.session_id, "failed", error=f"未知的执行引擎: {engine}")
        raise ValueError(f"未知的执行引擎: {engine}")

    model_store = ModelConfigStore(settings.state_db_path)
    model_cfg = model_store.resolve(settings)
    effective_settings = model_store.apply_to_settings(settings, model_cfg)

    if knowledge_store is None:
        knowledge_store = KnowledgeStore(settings.state_db_path.parent / "knowledge")
    if plugin_store is None:
        plugin_store = PluginStore(
            settings.state_db_path,
            master_secret=settings.internal_api_token or settings.admin_password,
        )

    workspace = session_store.workspace_dir(session.session_id)
    inputs_dir, outputs_dir = session_store._ensure_workspace(session.session_id)
    knowledge_mounts = list(project.knowledge_mounts or [])
    plugin_mounts = list(project.plugin_mounts or [])

    if knowledge_mounts:
        try:
            knowledge_store.materialize_mounted_workspace(
                knowledge_mounts, workspace / "knowledge"
            )
        except Exception:  # noqa: BLE001 - 物化失败不阻断主流程
            pass
    if plugin_mounts:
        try:
            materialize_mounted_skills(plugin_store, plugin_mounts, workspace / "skills")
        except Exception:  # noqa: BLE001 - 物化失败不阻断主流程
            pass

    knowledge_manifest = ""
    if knowledge_mounts:
        try:
            knowledge_manifest = knowledge_store.resolve_mounts(
                knowledge_mounts
            ).context_markdown
        except Exception:  # noqa: BLE001 - 清单生成失败时优雅降级为空
            knowledge_manifest = ""
    plugin_manifest = ""
    mounted_plugins: list[str] = []
    if plugin_mounts:
        try:
            plugins = resolve_mounted_plugins(plugin_store, plugin_mounts)
            plugin_manifest = build_plugin_skill_manifest(plugins)
            mounted_plugins = [p.slug for p in plugins]
        except Exception:  # noqa: BLE001
            plugin_manifest = ""

    if engine == "claude_code":
        has_api_key = bool(model_cfg.effective_anthropic_token.strip())
    else:
        has_api_key = bool(model_cfg.openai_api_key.strip())

    input_files = _list_input_filenames(inputs_dir)
    session_store.update_status(session.session_id, "running")

    try:
        if mock_ai or not has_api_key:
            output_text, summary = _write_mock_result(
                project, session, engine, outputs_dir, input_files
            )
        elif engine == "builtin":
            deps = _SessionDeps(
                settings=effective_settings,
                mock_ai=mock_ai,
                inputs_dir=inputs_dir,
                outputs_dir=outputs_dir,
                knowledge_store=knowledge_store if knowledge_mounts else None,
                knowledge_mounts=knowledge_mounts,
                plugin_store=plugin_store if plugin_mounts else None,
                plugin_mounts=plugin_mounts,
            )
            output_text = await _run_builtin_session(
                effective_settings,
                model_cfg,
                project,
                session,
                deps,
                knowledge_manifest=knowledge_manifest,
                plugin_manifest=plugin_manifest,
                input_files=input_files,
                timeout_seconds=effective_settings.llm_timeout_seconds,
            )
            summary = (
                next((ln.strip() for ln in output_text.splitlines() if ln.strip()), "")
                or f"项目「{project.name}」守候会话已完成"
            )[:200]
        else:
            output_text = await _run_cli_session(
                effective_settings,
                model_cfg,
                project,
                session,
                engine,
                workspace,
                knowledge_manifest=knowledge_manifest,
                plugin_manifest=plugin_manifest,
                input_files=input_files,
            )
            summary = (
                next((ln.strip() for ln in output_text.splitlines() if ln.strip()), "")
                or f"项目「{project.name}」守候会话已完成"
            )[:200]
    except Exception as exc:  # noqa: BLE001 - 标记失败并向上抛出
        session_store.update_status(session.session_id, "failed", error=str(exc)[:1000])
        raise

    duration_ms = int(round((time.perf_counter() - started) * 1000))
    return session_store.complete_session(
        session.session_id,
        output_text=output_text,
        summary=summary,
        engine_used=engine,
        duration_ms=duration_ms,
        mounted_knowledge=knowledge_mounts,
        mounted_plugins=mounted_plugins,
    )
