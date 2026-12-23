from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from inno_scout.config import PatrolConfig


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    INTAKE = "intake"
    PLANNING = "planning"
    ACTIVE = "active"
    PAUSED = "paused"


class IntakeField(BaseModel):
    """AI 动态向用户索取的单个信息字段。"""

    key: str
    label: str
    field_type: str = "text"  # text | textarea | number | select
    required: bool = True
    placeholder: str = ""
    default: str = ""
    help_text: str = ""
    options: list[str] = Field(default_factory=list)


class OutputSpec(BaseModel):
    """人工限定的长期值守输出规范。"""

    language: str = "zh"
    summary_style: str = "concise"  # concise | detailed
    notify_min_severity: str = "warning"  # info | warning | critical
    custom_instructions: str = ""


class NotificationConfig(BaseModel):
    """项目级通知通道配置。"""

    feishu_webhook_url: str = ""
    feishu_webhook_secret: str = ""
    generic_webhook_url: str = ""
    generic_webhook_token: str = ""
    cooldown_minutes: int = 60


class ScheduledTaskSpec(BaseModel):
    """AI 定制的单条值守任务描述。"""

    name: str
    category: str = "health"  # health | security
    description: str
    enabled: bool = True


class ProjectPlan(BaseModel):
    """AI 定制并可由人工限定的值守行程与执行计划。"""

    summary: str = ""
    interval_minutes: int = 15
    tasks: list[ScheduledTaskSpec] = Field(default_factory=list)
    output_spec: OutputSpec = Field(default_factory=OutputSpec)
    patrol_config: PatrolConfig = Field(default_factory=PatrolConfig)


class ProjectRecord(BaseModel):
    """平台中的一个无人值守 AI Agent 项目。"""

    id: int
    name: str
    role: str = "ops_patrol"
    goal: str = ""
    status: ProjectStatus = ProjectStatus.DRAFT
    intake_questions: list[IntakeField] = Field(default_factory=list)
    intake_answers: dict[str, Any] = Field(default_factory=dict)
    plan: ProjectPlan | None = None
    notification: NotificationConfig = Field(default_factory=NotificationConfig)
    knowledge_mounts: list[str] = Field(default_factory=list)
    plugin_mounts: list[int] = Field(default_factory=list)
    runtime_engine: str = "builtin"  # builtin | codex | claude_code
    execution_mode: Literal["patrol", "standby"] = "patrol"
    # 守候模式 API Key 仅暴露前缀（完整明文只在生成/轮换时返回一次，库中只存 SHA-256 哈希）
    standby_api_key_prefix: str = ""
    runner_id: int | None = None
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    last_severity: str | None = None
    last_error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
