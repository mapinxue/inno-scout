from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class PluginRuntime(StrEnum):
    PYTHON = "python"
    TYPESCRIPT = "typescript"


class PluginSecretSummary(BaseModel):
    """前端展示用的插件环境变量摘要（敏感变量脱敏，普通变量展示明文）。"""

    id: int
    plugin_id: int
    key_name: str
    masked_value: str
    is_secret: bool = True
    description: str = ""
    updated_at: datetime


class PluginRecord(BaseModel):
    """插件完整记录（含 plugin.md、脚本源码、运行环境与脱敏密钥列表）。"""

    id: int
    slug: str
    name: str
    description: str = ""
    runtime: PluginRuntime = PluginRuntime.PYTHON
    enabled: bool = True
    plugin_md: str = ""
    script_code: str = ""
    timeout_seconds: int = 30
    secrets: list[PluginSecretSummary] = Field(default_factory=list)
    last_run_at: datetime | None = None
    last_run_ok: bool | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PluginExecutionResult(BaseModel):
    """插件单次运行结果。"""

    ok: bool
    exit_code: int
    duration_ms: float
    stdout: str = ""
    stderr: str = ""
    parsed_json: dict[str, Any] | list[Any] | None = None
    runtime: PluginRuntime


class RuntimeEnvStatus(BaseModel):
    """后端实际可用的脚本运行环境状态。"""

    python_available: bool
    python_version: str = ""
    typescript_available: bool
    typescript_version: str = ""
