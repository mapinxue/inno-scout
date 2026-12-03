from __future__ import annotations

from typing import Any

import httpx

from inno_scout.models import Finding, PatrolReport
from inno_scout.notifiers.base import BaseNotifier


class WebhookNotifier(BaseNotifier):
    """通用 JSON Webhook 通知器，可对接内部告警平台、值班系统或中转服务。"""

    name = "webhook"

    def __init__(
        self,
        url: str,
        bearer_token: str = "",
        timeout_seconds: float = 10.0,
    ) -> None:
        self.url = url
        self.bearer_token = bearer_token
        self.timeout_seconds = timeout_seconds

    def build_payload(self, report: PatrolReport, findings: list[Finding]) -> dict[str, Any]:
        return {
            "source": "inno-scout",
            "patrol_name": report.patrol_name,
            "overall_severity": report.overall_severity.value,
            "executive_summary": report.executive_summary,
            "analyzer": report.analyzer_name,
            "generated_at": report.generated_at.isoformat(),
            "findings": [f.model_dump(mode="json") for f in findings],
        }

    async def send(self, report: PatrolReport, findings: list[Finding]) -> None:
        headers = {"Content-Type": "application/json"}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"

        payload = self.build_payload(report, findings)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(self.url, json=payload, headers=headers)
            resp.raise_for_status()
