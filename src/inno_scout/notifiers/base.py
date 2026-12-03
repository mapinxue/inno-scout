from __future__ import annotations

from abc import ABC, abstractmethod

from inno_scout.models import Finding, PatrolReport


class BaseNotifier(ABC):
    """通知通道抽象接口（飞书 / Webhook / 邮件 / Slack 等）。"""

    name: str

    @abstractmethod
    async def send(self, report: PatrolReport, findings: list[Finding]) -> None:
        """发送巡查告警或摘要。"""
