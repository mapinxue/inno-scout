from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Any

import httpx

from inno_scout.models import Finding, PatrolReport, Severity
from inno_scout.notifiers.base import BaseNotifier

SEVERITY_TEMPLATE_COLOR = {
    Severity.OK: "green",
    Severity.INFO: "blue",
    Severity.WARNING: "orange",
    Severity.CRITICAL: "red",
}


class FeishuNotifier(BaseNotifier):
    """飞书自定义机器人 Webhook 通知器（支持签名校验 + 交互卡片）。"""

    name = "feishu"

    def __init__(self, webhook_url: str, secret: str = "", timeout_seconds: float = 10.0) -> None:
        self.webhook_url = webhook_url
        self.secret = secret
        self.timeout_seconds = timeout_seconds

    def _build_sign(self, timestamp: str) -> str:
        string_to_sign = f"{timestamp}\n{self.secret}"
        hmac_code = hmac.new(
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        return base64.b64encode(hmac_code).decode("utf-8")

    def build_payload(self, report: PatrolReport, findings: list[Finding]) -> dict[str, Any]:
        template = SEVERITY_TEMPLATE_COLOR.get(report.overall_severity, "blue")
        lines = [f"**巡查摘要**：{report.executive_summary}"]

        if findings:
            lines.append("\n**本次需关注的异常项**：")
            for idx, item in enumerate(findings, start=1):
                lines.append(
                    f"{idx}. **[{item.severity.value.upper()}] [{item.category.value}] "
                    f"{item.service}** - {item.title}\n"
                    f"   - 说明：{item.description}\n"
                    f"   - 建议：{item.recommendation}"
                )
        else:
            lines.append("\n暂无新增需要立即处置的异常。")

        payload: dict[str, Any] = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "template": template,
                    "title": {
                        "tag": "plain_text",
                        "content": f"[inno-scout] {report.patrol_name} ({report.overall_severity.value.upper()})",
                    },
                },
                "elements": [
                    {
                        "tag": "markdown",
                        "content": "\n".join(lines),
                    },
                    {
                        "tag": "note",
                        "elements": [
                            {
                                "tag": "plain_text",
                                "content": f"Analyzer: {report.analyzer_name} | {report.generated_at.strftime('%Y-%m-%d %H:%M:%S UTC')}",
                            }
                        ],
                    },
                ],
            },
        }

        if self.secret:
            ts = str(int(time.time()))
            payload["timestamp"] = ts
            payload["sign"] = self._build_sign(ts)

        return payload

    async def send(self, report: PatrolReport, findings: list[Finding]) -> None:
        payload = self.build_payload(report, findings)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(self.webhook_url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            if data.get("code", 0) != 0:
                raise RuntimeError(f"Feishu webhook error: {data}")
