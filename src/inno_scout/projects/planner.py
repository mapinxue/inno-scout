from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from inno_scout.ai import build_chat_model
from inno_scout.config import (
    AppSettings,
    HealthCheckConfig,
    PatrolConfig,
    PatrolDefaults,
    SecurityCheckConfig,
    ServiceTarget,
)
from inno_scout.knowledge import KnowledgeStore
from inno_scout.knowledge.tools import register_knowledge_tools
from inno_scout.plugins import PluginStore
from inno_scout.plugins.skills import (
    build_plugin_skill_manifest,
    register_plugin_skill_tools,
    resolve_mounted_plugins,
)
from inno_scout.projects.models import (
    IntakeField,
    OutputSpec,
    ProjectPlan,
    ProjectRecord,
    ScheduledTaskSpec,
)

INTAKE_SYSTEM_PROMPT = """你是一名资深运维架构师与 AI Agent 编排顾问。
管理员刚刚创建了一个无人值守的运维值守项目，并描述了项目目标。
请分析该目标，判断启动无人值守巡查前必须向管理员索取哪些关键信息。
当项目挂载了知识库时，你只会看到一份轻量参考清单（文档路径 + 20-80 字简介），不会自动看到全文；
请根据简介判断相关性后，使用 list_mounted_knowledge / search_mounted_knowledge / read_knowledge_file 工具按需读取服务器清单、运维手册或规范文档，再提出问题。
当项目挂载了插件技能时，你只会看到一份轻量插件技能清单；请按需使用 list_mounted_plugins / read_plugin_skill / run_mounted_plugin 工具了解挂载能力，并在提问中考虑这些能力。
要求：
1. 必须包含 key 为 "services"（field_type="textarea"，每行一个服务，格式：服务名|URL|健康检查路径）和 "interval_minutes"（field_type="number"，巡查频率分钟）两个核心字段，方便后续自动生成可执行巡查计划。
2. 总共 4 到 6 个高价值中文问题，简洁务实，给出合理的 placeholder 与默认值。
"""

PLAN_SYSTEM_PROMPT = """你是一名资深 SRE 与 AI Agent 调度规划师。
请根据项目目标与管理员填写的信息，定制一份长期无人值守运行行程与输出规范：
- summary：2-3 句中文说明该 Agent 的值守方案与工作节奏；
- interval_minutes：建议的值守周期（分钟，正整数）；
- tasks：2-5 条具体可执行的健康与安全巡查任务；
- output_spec：限定长期值守输出语言、风格、最低告警等级与附加约束。
当项目挂载了知识库时，你只会看到一份轻量参考清单（文档路径 + 20-80 字简介），不会自动看到全文；
请使用 list_mounted_knowledge / search_mounted_knowledge / read_knowledge_file 工具按需读取相关文档，使行程与约束贴合实际运维手册与规范。
当项目挂载了插件技能时，请结合轻量插件技能清单，按需使用 list_mounted_plugins / read_plugin_skill / run_mounted_plugin 工具，把插件能力纳入巡查任务规划。
"""


@dataclass
class _PlannerDeps:
    knowledge_store: KnowledgeStore | None = None
    knowledge_mounts: list[str] | None = None
    plugin_store: PluginStore | None = None
    plugin_mounts: list[int] | None = None


class _IntakePayload(BaseModel):
    questions: list[IntakeField] = Field(default_factory=list)


class _PlanPayload(BaseModel):
    summary: str
    interval_minutes: int = 15
    tasks: list[ScheduledTaskSpec] = Field(default_factory=list)
    output_spec: OutputSpec = Field(default_factory=OutputSpec)


def _default_ops_questions(goal: str) -> list[IntakeField]:
    want_security = any(k in goal.lower() for k in ("安全", "证书", "tls", "ssl", "security", "头"))
    return [
        IntakeField(
            key="services",
            label="需要值守的服务列表",
            field_type="textarea",
            required=True,
            placeholder="user-api|https://httpbin.org|/status/200\norder-service|https://httpbin.org|/delay/1",
            default="user-api|https://httpbin.org|/status/200\norder-service|https://httpbin.org|/delay/1",
            help_text="每行一个服务，支持「服务名|BaseURL|健康路径」或直接填写 URL。",
        ),
        IntakeField(
            key="owner",
            label="默认负责团队 / 值班人",
            field_type="text",
            required=True,
            placeholder="backend-team",
            default="sre-team",
            help_text="用于异常归属与告警卡片展示。",
        ),
        IntakeField(
            key="interval_minutes",
            label="期望值守频率（分钟）",
            field_type="number",
            required=True,
            placeholder="15",
            default="15",
            help_text="Agent 每隔多少分钟自动巡查一次。",
        ),
        IntakeField(
            key="latency_warn_ms",
            label="接口延迟预警阈值（毫秒）",
            field_type="number",
            required=False,
            placeholder="1500",
            default="1500",
            help_text="超过该响应耗时将触发 Warning 级别告警。",
        ),
        IntakeField(
            key="security_level",
            label="安全巡查强度",
            field_type="select",
            required=True,
            default="standard" if want_security else "basic",
            options=["basic", "standard"],
            help_text="basic：检查 TLS 证书与安全头；standard：额外检测常见配置暴露路径。",
        ),
        IntakeField(
            key="output_requirement",
            label="长期值守输出要求",
            field_type="textarea",
            required=False,
            placeholder="仅在 Warning 及以上时推送告警，给出简明根因猜测与排查命令建议",
            default="每次巡查产出简洁中文摘要；发现异常时明确指出影响面与可执行排查建议。",
            help_text="限定 AI 每次输出报告的风格、重点与告警口径。",
        ),
    ]


def parse_services_from_answers(
    project_name: str,
    answers: dict[str, Any],
) -> PatrolConfig:
    raw_services = str(answers.get("services") or "").strip()
    owner = str(answers.get("owner") or "sre-team").strip() or "sre-team"
    try:
        latency_warn_ms = max(100, int(answers.get("latency_warn_ms") or 1500))
    except (TypeError, ValueError):
        latency_warn_ms = 1500

    security_level = str(answers.get("security_level") or "basic").strip().lower()
    sensitive_paths = ["/.env", "/actuator/env"] if security_level == "standard" else []

    targets: list[ServiceTarget] = []
    for idx, line in enumerate(raw_services.splitlines(), start=1):
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        parts = [p.strip() for p in clean.split("|")]
        if len(parts) >= 2:
            svc_name = parts[0] or f"service-{idx}"
            base_url = parts[1]
            health_path = parts[2] if len(parts) >= 3 and parts[2] else "/health"
        else:
            base_url = parts[0]
            parsed = urlparse(base_url)
            svc_name = (parsed.hostname or f"service-{idx}").replace(".", "-")
            health_path = parsed.path or "/"
            if parsed.scheme and parsed.netloc:
                base_url = f"{parsed.scheme}://{parsed.netloc}"

        if not base_url.startswith(("http://", "https://")):
            base_url = f"https://{base_url}"

        targets.append(
            ServiceTarget(
                name=svc_name,
                owner=owner,
                base_url=base_url,
                health=HealthCheckConfig(
                    enabled=True,
                    path=health_path,
                    expected_status=[200],
                    latency_warn_ms=latency_warn_ms,
                ),
                security=SecurityCheckConfig(
                    enabled=True,
                    check_tls=True,
                    check_headers=True,
                    sensitive_paths=sensitive_paths,
                ),
            )
        )

    if not targets:
        targets.append(
            ServiceTarget(
                name="demo-api",
                owner=owner,
                base_url="https://httpbin.org",
                health=HealthCheckConfig(
                    enabled=True,
                    path="/status/200",
                    latency_warn_ms=latency_warn_ms,
                ),
                security=SecurityCheckConfig(enabled=True, check_tls=True, check_headers=True),
            )
        )

    return PatrolConfig(
        patrol_name=project_name,
        defaults=PatrolDefaults(
            timeout_seconds=10.0,
            latency_warn_ms=latency_warn_ms,
            cert_warn_days=14,
            cooldown_minutes=60,
        ),
        services=targets,
    )


def _knowledge_block(knowledge_context: str) -> str:
    context = (knowledge_context or "").strip()
    if not context:
        return ""
    return (
        "\n\n参考知识库挂载清单（轻量索引，仅路径 / 标题 / 20-80 字简介，未展开全文；"
        "请按需调用 list_mounted_knowledge / search_mounted_knowledge / "
        "read_knowledge_file 工具读取具体文档）：\n"
        f"{context}"
    )


def _plugin_block(manifest: str) -> str:
    context = (manifest or "").strip()
    if not context:
        return ""
    return (
        "\n\n已挂载插件技能参考清单（仅轻量元数据，未展开 Skill 文档与源码；"
        "请按需调用 list_mounted_plugins / read_plugin_skill / run_mounted_plugin 工具）：\n"
        f"{context}"
    )


class ProjectPlanner:
    """基于 PydanticAI Agent 的信息索取与巡查行程定制器（含本地规则兜底）。"""

    def __init__(
        self,
        settings: AppSettings,
        *,
        mock_ai: bool = False,
        settings_provider: Callable[[], AppSettings] | None = None,
        knowledge_store: KnowledgeStore | None = None,
        plugin_store: PluginStore | None = None,
    ) -> None:
        self.settings = settings
        self.mock_ai = mock_ai
        self._settings_provider = settings_provider
        self._knowledge_store = knowledge_store
        self._plugin_store = plugin_store
        self._intake_agent: Agent[_PlannerDeps, _IntakePayload] | None = None
        self._plan_agent: Agent[_PlannerDeps, _PlanPayload] | None = None
        self._agents_key: tuple[str, str, str, float] | None = None

    def _effective_settings(self) -> AppSettings:
        if self._settings_provider is not None:
            try:
                return self._settings_provider()
            except Exception:  # noqa: BLE001 - 动态解析失败时回退到初始配置
                return self.settings
        return self.settings

    def _get_agents(
        self,
    ) -> tuple[
        Agent[_PlannerDeps, _IntakePayload] | None,
        Agent[_PlannerDeps, _PlanPayload] | None,
    ]:
        """每次调用按最新统一模型配置构建 / 复用 Agent（UI 保存后零重启生效）。"""
        settings = self._effective_settings()
        if self.mock_ai or not bool(settings.llm_api_key.strip()):
            return None, None
        signature = (
            settings.llm_api_key.strip(),
            settings.llm_base_url.strip(),
            settings.llm_model.strip(),
            float(settings.llm_timeout_seconds),
        )
        if self._agents_key == signature and self._intake_agent is not None:
            return self._intake_agent, self._plan_agent
        chat_model = build_chat_model(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
        intake_agent: Agent[_PlannerDeps, _IntakePayload] = Agent(
            model=chat_model,
            deps_type=_PlannerDeps,
            output_type=_IntakePayload,
            instructions=INTAKE_SYSTEM_PROMPT,
            retries=2,
            model_settings={"temperature": 0.2},
        )
        plan_agent: Agent[_PlannerDeps, _PlanPayload] = Agent(
            model=chat_model,
            deps_type=_PlannerDeps,
            output_type=_PlanPayload,
            instructions=PLAN_SYSTEM_PROMPT,
            retries=2,
            model_settings={"temperature": 0.2},
        )
        register_knowledge_tools(intake_agent)
        register_knowledge_tools(plan_agent)
        register_plugin_skill_tools(
            intake_agent,
            get_store=lambda ctx: ctx.deps.plugin_store,
            get_mounts=lambda ctx: ctx.deps.plugin_mounts or [],
        )
        register_plugin_skill_tools(
            plan_agent,
            get_store=lambda ctx: ctx.deps.plugin_store,
            get_mounts=lambda ctx: ctx.deps.plugin_mounts or [],
        )
        self._intake_agent = intake_agent
        self._plan_agent = plan_agent
        self._agents_key = signature
        return self._intake_agent, self._plan_agent

    def _deps(
        self,
        knowledge_store: KnowledgeStore | None,
        knowledge_mounts: list[str] | None,
        plugin_store: PluginStore | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> _PlannerDeps:
        return _PlannerDeps(
            knowledge_store=knowledge_store or self._knowledge_store,
            knowledge_mounts=list(knowledge_mounts or []),
            plugin_store=plugin_store or self._plugin_store,
            plugin_mounts=list(plugin_mounts or []),
        )

    def _plugin_manifest(
        self,
        plugin_store: PluginStore | None,
        plugin_mounts: list[int] | None,
    ) -> str:
        store = plugin_store or self._plugin_store
        if store is None or not plugin_mounts:
            return ""
        try:
            return build_plugin_skill_manifest(
                resolve_mounted_plugins(store, plugin_mounts)
            )
        except Exception:  # noqa: BLE001 - 清单生成失败时优雅降级为空
            return ""

    async def generate_intake_questions(
        self,
        project: ProjectRecord,
        goal: str,
        *,
        knowledge_context: str = "",
        knowledge_store: KnowledgeStore | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_store: PluginStore | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> list[IntakeField]:
        fallback = _default_ops_questions(goal)
        intake_agent, _ = self._get_agents()
        if intake_agent is None:
            return fallback

        effective_plugin_store = plugin_store or self._plugin_store
        effective_plugin_mounts = (
            list(plugin_mounts) if plugin_mounts is not None else list(project.plugin_mounts)
        )
        plugin_manifest = self._plugin_manifest(
            effective_plugin_store, effective_plugin_mounts
        )
        user_prompt = (
            f"项目名称：{project.name}\nAgent 角色：{project.role}\n项目目标：{goal}"
            f"{_knowledge_block(knowledge_context)}{_plugin_block(plugin_manifest)}"
        )
        try:
            result = await intake_agent.run(
                user_prompt,
                deps=self._deps(
                    knowledge_store,
                    knowledge_mounts if knowledge_mounts is not None else project.knowledge_mounts,
                    effective_plugin_store,
                    effective_plugin_mounts,
                ),
            )
            parsed = list(result.output.questions)
            keys = {q.key for q in parsed}
            if "services" not in keys:
                parsed.insert(0, fallback[0])
            if "interval_minutes" not in keys:
                parsed.append(fallback[2])
            return parsed or fallback
        except Exception:
            return fallback

    async def generate_plan(
        self,
        project: ProjectRecord,
        answers: dict[str, Any],
        *,
        knowledge_context: str = "",
        knowledge_store: KnowledgeStore | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_store: PluginStore | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> ProjectPlan:
        patrol_config = parse_services_from_answers(project.name, answers)
        try:
            interval = max(1, int(answers.get("interval_minutes") or 15))
        except (TypeError, ValueError):
            interval = 15

        custom_req = str(answers.get("output_requirement") or "").strip()
        default_tasks = [
            ScheduledTaskSpec(
                name="HTTP 可用性与延迟探针",
                category="health",
                description=f"每 {interval} 分钟并发探测 {len(patrol_config.services)} 个服务的健康接口，校验状态码与响应耗时（预警阈值 {patrol_config.defaults.latency_warn_ms}ms）。",
                enabled=True,
            ),
            ScheduledTaskSpec(
                name="TLS 证书与基础安全头巡查",
                category="security",
                description="检查 HTTPS 证书剩余有效期（小于 14 天预警）及关键安全响应头配置完整性。",
                enabled=True,
            ),
        ]
        default_plan = ProjectPlan(
            summary=(
                f"已为「{project.name}」定制全天候无人值守运维行程：每 {interval} 分钟巡查 "
                f"{len(patrol_config.services)} 个核心服务的健康与安全状态，异常自动汇总并按冷却策略触发通知。"
            ),
            interval_minutes=interval,
            tasks=default_tasks,
            output_spec=OutputSpec(
                language="zh",
                summary_style="concise",
                notify_min_severity="warning",
                custom_instructions=custom_req
                or "输出简洁中文结论，对异常项给出明确排查建议。",
            ),
            patrol_config=patrol_config,
        )

        _, plan_agent = self._get_agents()
        if plan_agent is None:
            return default_plan

        effective_plugin_store = plugin_store or self._plugin_store
        effective_plugin_mounts = (
            list(plugin_mounts) if plugin_mounts is not None else list(project.plugin_mounts)
        )
        plugin_manifest = self._plugin_manifest(
            effective_plugin_store, effective_plugin_mounts
        )
        user_prompt = (
            f"项目名称：{project.name}\n"
            f"项目目标：{project.goal}\n"
            f"管理员填写的信息：{json.dumps(answers, ensure_ascii=False, indent=2)}"
            f"{_knowledge_block(knowledge_context)}{_plugin_block(plugin_manifest)}"
        )
        try:
            result = await plan_agent.run(
                user_prompt,
                deps=self._deps(
                    knowledge_store,
                    knowledge_mounts if knowledge_mounts is not None else project.knowledge_mounts,
                    effective_plugin_store,
                    effective_plugin_mounts,
                ),
            )
            payload = result.output
            return ProjectPlan(
                summary=payload.summary or default_plan.summary,
                interval_minutes=max(1, payload.interval_minutes or interval),
                tasks=payload.tasks or default_tasks,
                output_spec=payload.output_spec or default_plan.output_spec,
                patrol_config=patrol_config,
            )
        except Exception:
            return default_plan
