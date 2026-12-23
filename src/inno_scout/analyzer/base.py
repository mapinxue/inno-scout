from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from inno_scout.models import Observation, PatrolReport

if TYPE_CHECKING:
    from inno_scout.knowledge import KnowledgeStore
    from inno_scout.plugins import PluginStore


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
        knowledge_store: KnowledgeStore | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_store: PluginStore | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> PatrolReport:
        """分析观测数据并生成结构化 PatrolReport。

        extra_context 为项目挂载知识库的轻量参考清单（路径 / 标题 / 20-80 字简介）；
        knowledge_store + knowledge_mounts 用于按需调用知识读取工具（严格限制在挂载范围内）；
        plugin_store + plugin_mounts 用于按需读取并执行已挂载的插件技能（严格限制在挂载范围内）。
        """
