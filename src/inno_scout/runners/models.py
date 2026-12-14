from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field

from inno_scout.config import PatrolConfig


class RunnerStatus(StrEnum):
    PENDING = "pending"
    ONLINE = "online"
    OFFLINE = "offline"


class RunnerTaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class RunnerRecord(BaseModel):
    """注册在控制面的远程 Target Runner 节点。"""

    id: int
    name: str
    description: str = ""
    hostname: str = ""
    version: str = ""
    capabilities: list[str] = Field(default_factory=list)
    last_seen_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def status(self) -> RunnerStatus:
        if self.last_seen_at is None:
            return RunnerStatus.PENDING
        if datetime.now(UTC) - self.last_seen_at <= timedelta(seconds=60):
            return RunnerStatus.ONLINE
        return RunnerStatus.OFFLINE

    def to_public_dict(self) -> dict[str, object]:
        data = self.model_dump(mode="json")
        data["status"] = self.status.value
        return data


class RunnerTaskRecord(BaseModel):
    """控制面派发给 Target Runner 的单次巡查任务。"""

    id: int
    project_id: int
    runner_id: int
    patrol_config: PatrolConfig
    dry_run: bool = False
    notify_on_ok: bool = False
    status: RunnerTaskStatus = RunnerTaskStatus.PENDING
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    claimed_at: datetime | None = None
    completed_at: datetime | None = None
