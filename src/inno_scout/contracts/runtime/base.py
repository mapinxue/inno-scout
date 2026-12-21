from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

from inno_scout.contracts.models import ContractIndex, Playbook, RiskItem, TriageInfo


class ContractReviewRequest(BaseModel):
    """一次合同审查 runtime 调用的输入。"""

    review_id: int
    title: str
    index: ContractIndex
    playbook: Playbook
    knowledge_context: str = ""


class RuntimeOutcome(BaseModel):
    """runtime 产出的候选结果（尚未经过确定性锚点校验）。"""

    runtime: str
    summary: str = ""
    risks: list[RiskItem] = Field(default_factory=list)
    triage: TriageInfo | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    model: str = ""
    cost_usd: float | None = None
    session_id: str = ""


class BaseContractRuntime(ABC):
    """可插拔 Agent Runtime 抽象：控制面与执行引擎解耦的边界。"""

    name: str

    @abstractmethod
    async def review(self, request: ContractReviewRequest) -> RuntimeOutcome:
        """执行一次合同审查，返回候选风险（随后由控制面做确定性锚点校验）。"""
