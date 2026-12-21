from __future__ import annotations

from abc import ABC, abstractmethod

from inno_scout.models import Observation, PatrolReport


class BaseAnalyzer(ABC):
    """AI 分析层统一抽象：输入一批客观观测，输出结构化巡查报告。"""

    name: str

    @abstractmethod
    async def analyze(
        self,
        patrol_name: str,
        observations: list[Observation],
        *,
        extra_context: str = "",
    ) -> PatrolReport:
        """分析观测数据并生成结构化 PatrolReport。

        extra_context 为项目挂载的知识库上下文（服务器信息 / 运维 Runbook / 约束）。
        """
