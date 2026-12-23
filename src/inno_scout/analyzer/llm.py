from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

from inno_scout.ai import build_chat_model
from inno_scout.analyzer.base import BaseAnalyzer
from inno_scout.knowledge import KnowledgeStore
from inno_scout.knowledge.tools import register_knowledge_tools
from inno_scout.models import Finding, Observation, PatrolReport, Severity
from inno_scout.plugins import PluginStore
from inno_scout.plugins.skills import (
    build_plugin_skill_manifest,
    register_plugin_skill_tools,
    resolve_mounted_plugins,
)

SYSTEM_PROMPT = """你是一名资深 SRE 与应用安全工程师，负责对内部服务的自动化巡查数据进行综合研判。

你会收到一批结构化的巡查观测数据（包含健康检查与安全巡查两类信号），也可以调用工具进一步查看失败项或单个服务的明细。
当项目挂载了知识库时，你只会看到一份轻量参考清单（文档路径 + 20-80 字简介），不会自动看到全文；
请根据简介判断相关性后，使用 list_mounted_knowledge / search_mounted_knowledge / read_knowledge_file 工具按需读取具体文档（服务器信息 / 运维 Runbook / 业务约束），再下结论。
当项目挂载了插件技能时，你也只会看到一份轻量插件技能清单；请按需使用 list_mounted_plugins / read_plugin_skill / run_mounted_plugin 工具读取 Skill 文档并执行挂载插件，不要臆造其输出。
请完成以下工作：
1. 综合评估整体风险等级（ok / info / warning / critical）。
2. 将异常或值得关注的问题提炼为清晰的 findings，避免机械重复原始字段；如果同一服务同时出现健康与安全异常，请指出潜在关联。
3. 为每条 finding 提供具体、可执行的排查或修复建议（recommendation）。
4. 使用中文输出清晰简洁的 executive_summary 与每条 finding。
"""


class _LLMReportPayload(BaseModel):
    overall_severity: Severity
    executive_summary: str
    findings: list[Finding] = Field(default_factory=list)


@dataclass
class PatrolDeps:
    patrol_name: str
    observations: list[Observation]
    knowledge_store: KnowledgeStore | None = None
    knowledge_mounts: list[str] | None = None
    plugin_store: PluginStore | None = None
    plugin_mounts: list[int] | None = None


def _create_patrol_agent(
    *,
    api_key: str,
    base_url: str,
    model: str,
    timeout_seconds: float,
) -> Agent[PatrolDeps, _LLMReportPayload]:
    chat_model = build_chat_model(
        api_key=api_key,
        base_url=base_url,
        model=model,
        timeout_seconds=timeout_seconds,
    )
    agent: Agent[PatrolDeps, _LLMReportPayload] = Agent(
        model=chat_model,
        deps_type=PatrolDeps,
        output_type=_LLMReportPayload,
        instructions=SYSTEM_PROMPT,
        retries=2,
        model_settings={"temperature": 0.1},
    )

    @agent.tool
    def get_failed_observations(ctx: RunContext[PatrolDeps]) -> list[dict[str, Any]]:
        """获取本次巡查中所有未通过（passed=False）的异常观测明细。"""
        return [
            o.model_dump(mode="json")
            for o in ctx.deps.observations
            if not o.passed
        ]

    @agent.tool
    def get_service_observations(
        ctx: RunContext[PatrolDeps],
        service_name: str,
    ) -> list[dict[str, Any]]:
        """按服务名查询该服务本次巡查的所有健康与安全观测明细。"""
        return [
            o.model_dump(mode="json")
            for o in ctx.deps.observations
            if o.service == service_name
        ]

    register_knowledge_tools(agent)
    register_plugin_skill_tools(
        agent,
        get_store=lambda ctx: ctx.deps.plugin_store,
        get_mounts=lambda ctx: ctx.deps.plugin_mounts or [],
    )
    return agent


class OpenAIAnalyzer(BaseAnalyzer):
    """基于 PydanticAI Agent 的结构化巡查研判器（原生自动校验重试 + Tool Calling）。"""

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
        self.name = f"pydantic-ai:{model}"
        self._agent = _create_patrol_agent(
            api_key=api_key,
            base_url=base_url,
            model=model,
            timeout_seconds=timeout_seconds,
        )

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
        serialized = [obs.model_dump(mode="json") for obs in observations]
        user_prompt = (
            f"巡查任务名称：{patrol_name}\n"
            f"观测总数：{len(observations)}\n"
            f"原始观测数据（JSON）：\n{json.dumps(serialized, ensure_ascii=False, indent=2)}"
        )
        context = (extra_context or "").strip()
        if context:
            user_prompt += (
                "\n\n项目挂载知识库参考清单（仅路径 / 标题 / 简介，未展开全文；"
                "请按需调用 list_mounted_knowledge / search_mounted_knowledge / "
                "read_knowledge_file 工具读取具体文档）：\n"
                f"{context}"
            )
        mounts = list(plugin_mounts or [])
        if plugin_store is not None and mounts:
            try:
                manifest = build_plugin_skill_manifest(
                    resolve_mounted_plugins(plugin_store, mounts)
                )
            except Exception:  # noqa: BLE001 - 清单生成失败不阻断主流程
                manifest = ""
            if manifest and manifest not in user_prompt:
                user_prompt += (
                    "\n\n项目挂载插件技能参考清单（仅轻量元数据；"
                    "请按需调用 list_mounted_plugins / read_plugin_skill / "
                    "run_mounted_plugin 工具读取 Skill 文档并执行）：\n"
                    f"{manifest}"
                )

        deps = PatrolDeps(
            patrol_name=patrol_name,
            observations=observations,
            knowledge_store=knowledge_store,
            knowledge_mounts=list(knowledge_mounts or []),
            plugin_store=plugin_store,
            plugin_mounts=mounts,
        )
        result = await self._agent.run(user_prompt, deps=deps)
        payload = result.output

        return PatrolReport(
            patrol_name=patrol_name,
            overall_severity=payload.overall_severity,
            executive_summary=payload.executive_summary,
            findings=payload.findings,
            analyzer_name=self.name,
        )
