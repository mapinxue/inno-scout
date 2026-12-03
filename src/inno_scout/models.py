from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class CheckCategory(StrEnum):
    HEALTH = "health"
    SECURITY = "security"


class Severity(StrEnum):
    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return {
            Severity.OK: 0,
            Severity.INFO: 1,
            Severity.WARNING: 2,
            Severity.CRITICAL: 3,
        }[self]


class Observation(BaseModel):
    """采集层产出的单条客观观测数据。"""

    service: str
    owner: str = "unassigned"
    category: CheckCategory
    check_name: str
    passed: bool
    severity_hint: Severity = Severity.OK
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)
    collected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Finding(BaseModel):
    """AI 分析后产出的结构化巡查发现。"""

    service: str
    category: CheckCategory
    severity: Severity
    title: str
    description: str
    evidence: list[str] = Field(default_factory=list)
    recommendation: str

    def fingerprint(self) -> str:
        """用于告警去重的稳定指纹。"""
        raw = f"{self.service}|{self.category.value}|{self.severity.value}|{self.title}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class PatrolReport(BaseModel):
    """单次巡查的完整报告（同时作为 LLM 的结构化输出目标）。"""

    patrol_name: str
    overall_severity: Severity
    executive_summary: str
    findings: list[Finding] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    analyzer_name: str = "unknown"

    @property
    def actionable_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity.rank >= Severity.WARNING.rank]
