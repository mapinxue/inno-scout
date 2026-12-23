from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EngineKind(StrEnum):
    CODEX = "codex"
    CLAUDE_CODE = "claude_code"


class EngineProbe(BaseModel):
    """CLI 引擎可用性探测结果。"""

    kind: str
    available: bool
    version: str = ""
    binary: str = ""
    detail: str = ""


class EngineRunResult(BaseModel):
    """一次 CLI 引擎执行的结果（含结构化输出与审计信息）。"""

    kind: str
    ok: bool
    exit_code: int = -1
    structured: dict[str, Any] | None = None
    raw_text: str = ""
    final_message: str = ""
    session_id: str = ""
    duration_ms: float = 0.0
    timed_out: bool = False
    error: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    model: str = ""
    cost_usd: float | None = None
    events: list[dict[str, Any]] = Field(default_factory=list)
    stderr_tail: str = ""
