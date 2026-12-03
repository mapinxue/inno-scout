from __future__ import annotations

from abc import ABC, abstractmethod

from inno_scout.config import PatrolDefaults, ServiceTarget
from inno_scout.models import CheckCategory, Observation


class BaseCollector(ABC):
    """所有巡查采集器的统一接口，后续可扩展日志/Prometheus/K8s/DB 采集器。"""

    name: str
    category: CheckCategory

    @abstractmethod
    async def collect(
        self,
        target: ServiceTarget,
        defaults: PatrolDefaults,
    ) -> list[Observation]:
        """对单个服务执行巡查并返回客观观测结果。"""
