from __future__ import annotations

import json
import re
from typing import Any

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from inno_scout.analyzer.base import BaseAnalyzer
from inno_scout.models import Finding, Observation, PatrolReport, Severity

SYSTEM_PROMPT = """你是一名资深 SRE 与应用安全工程师，负责对内部服务的自动化巡查数据进行综合研判。

你会收到一批结构化的巡查观测数据（包含健康检查与安全巡查两类信号）。
请完成以下工作：
1. 综合评估整体风险等级（ok / info / warning / critical）。
2. 将异常或值得关注的问题提炼为清晰的 findings，避免机械重复原始字段；如果同一服务同时出现健康与安全异常，请指出潜在关联。
3. 为每条 finding 提供具体、可执行的排查或修复建议（recommendation）。
4. 仅输出合法的 JSON 对象，不要包含任何额外的 Markdown 说明文字。

输出 JSON 必须严格符合以下字段结构：
{
  "overall_severity": "ok | info | warning | critical",
  "executive_summary": "1-3 句中文总结本次巡查整体结论",
  "findings": [
    {
      "service": "服务名",
      "category": "health | security",
      "severity": "ok | info | warning | critical",
      "title": "简短明确的问题标题",
      "description": "问题说明与影响评估",
      "evidence": ["关键证据1", "关键证据2"],
      "recommendation": "具体可执行的排查或修复建议"
    }
  ]
}
"""


class _LLMReportPayload(BaseModel):
    overall_severity: Severity
    executive_summary: str
    findings: list[Finding] = Field(default_factory=list)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    return json.loads(text)


class OpenAIAnalyzer(BaseAnalyzer):
    """基于 OpenAI 兼容协议的 AI 分析器（支持 OpenAI / DeepSeek / 豆包 / 内部网关等）。"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float = 45.0,
    ) -> None:
        if not api_key:
            raise ValueError("LLM_API_KEY is required for OpenAIAnalyzer (or run with --mock-ai)")
        self.model = model
        self.name = f"openai-compat:{model}"
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
        )

    async def analyze(
        self,
        patrol_name: str,
        observations: list[Observation],
    ) -> PatrolReport:
        serialized = [obs.model_dump(mode="json") for obs in observations]
        user_prompt = (
            f"巡查任务名称：{patrol_name}\n"
            f"观测总数：{len(observations)}\n"
            f"原始观测数据（JSON）：\n{json.dumps(serialized, ensure_ascii=False, indent=2)}"
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        try:
            resp = await self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.1,
                response_format={"type": "json_object"},
            )
        except Exception:
            # 部分 OpenAI 兼容后端不支持 response_format，自动降级为纯提示词约束
            resp = await self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.1,
            )

        content = resp.choices[0].message.content or "{}"
        parsed_dict = _extract_json_object(content)
        payload = _LLMReportPayload.model_validate(parsed_dict)

        return PatrolReport(
            patrol_name=patrol_name,
            overall_severity=payload.overall_severity,
            executive_summary=payload.executive_summary,
            findings=payload.findings,
            analyzer_name=self.name,
        )
