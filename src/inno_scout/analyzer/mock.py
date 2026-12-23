from __future__ import annotations

from typing import TYPE_CHECKING

from inno_scout.analyzer.base import BaseAnalyzer
from inno_scout.models import CheckCategory, Finding, Observation, PatrolReport, Severity

if TYPE_CHECKING:
    from inno_scout.knowledge import KnowledgeStore
    from inno_scout.plugins import PluginStore


class MockAnalyzer(BaseAnalyzer):
    """本地规则版 Mock 分析器：用于无 LLM API Key 时的本地联调与单元测试。"""

    name = "mock-rule-analyzer"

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
        findings: list[Finding] = []
        max_severity = Severity.OK

        for obs in observations:
            if obs.severity_hint.rank > max_severity.rank:
                max_severity = obs.severity_hint

            if not obs.passed:
                recommendation = (
                    "请检查目标服务进程状态、网关路由与最近变更日志。"
                    if obs.category == CheckCategory.HEALTH
                    else "请核查证书续期、反向代理安全头配置及敏感路径访问控制。"
                )
                findings.append(
                    Finding(
                        service=obs.service,
                        category=obs.category,
                        severity=obs.severity_hint,
                        title=f"[{obs.check_name}] {obs.summary}",
                        description=f"服务 {obs.service}（负责人：{obs.owner}）在 {obs.check_name} 检查中未通过。",
                        evidence=[f"summary={obs.summary}", f"metrics={obs.metrics}"],
                        recommendation=recommendation,
                    )
                )

        if not findings:
            summary = f"本次巡查共检查 {len(observations)} 项指标，所有服务健康与安全状态均正常。"
        else:
            summary = (
                f"本次巡查共检查 {len(observations)} 项指标，发现 {len(findings)} 个异常项，"
                f"最高风险等级为 {max_severity.value.upper()}。"
            )

        return PatrolReport(
            patrol_name=patrol_name,
            overall_severity=max_severity,
            executive_summary=summary,
            findings=findings,
            analyzer_name=self.name,
        )
