from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from inno_scout.ai import ModelConfig, ModelConfigStore, build_chat_model
from inno_scout.analyzer import BaseAnalyzer, MockAnalyzer, OpenAIAnalyzer
from inno_scout.collectors import DEFAULT_COLLECTORS
from inno_scout.config import AppSettings, PatrolConfig
from inno_scout.engines import CLI_ENGINE_KINDS, create_cli_engine
from inno_scout.engines.proc import run_cli_process
from inno_scout.knowledge import KnowledgeStore
from inno_scout.knowledge.tools import register_knowledge_tools
from inno_scout.models import Observation, PatrolReport
from inno_scout.plugins import PluginStore
from inno_scout.plugins.skills import (
    build_plugin_skill_manifest,
    materialize_mounted_skills,
    register_plugin_skill_tools,
    resolve_mounted_plugins,
)
from inno_scout.projects.models import ProjectRecord

VALID_RUNTIME_ENGINES: tuple[str, ...] = ("builtin", *CLI_ENGINE_KINDS)

# 透传给沙箱容器的环境变量（模型凭据 / 网关 / 代理 / 模型覆盖等）
_SANDBOX_ENV_KEYS: tuple[str, ...] = (
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "LLM_TIMEOUT_SECONDS",
    "MOCK_AI",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "ENGINE_TIMEOUT_SECONDS",
    "CODEX_MODEL",
    "CLAUDE_MODEL",
    "SANDBOX_MAX_CONCURRENT",
    "SANDBOX_MODE",
    "SANDBOX_VOLUME",
    "SANDBOX_IMAGE",
    "SANDBOX_MEMORY",
    "SANDBOX_CPUS",
    "SANDBOX_TIMEOUT_SECONDS",
)

CLI_PROMPT = (
    "请阅读当前目录下的 OBSERVATIONS.json（巡查观测数据）、OUTPUT_SCHEMA.json（输出 JSON Schema）"
    "以及若存在的 knowledge/INDEX.md（项目挂载知识库的轻量参考清单，仅路径与简介）；"
    "再根据清单用文件/检索工具按需读取 knowledge/ai/<path>（AI 提炼分析）或 "
    "knowledge/files/<path>（原文件完整 Markdown），综合研判服务健康与安全状况，"
    "若存在 skills/INDEX.md（项目挂载插件技能轻量清单），请按需读取 skills/<slug>/SKILL.md "
    "并通过 skills/<slug>/run.py（或 run.sh）以 JSON stdin 调用挂载插件技能，"
    "最终只输出符合 OUTPUT_SCHEMA.json 的 JSON。"
)


class ProjectSandboxRequest(BaseModel):
    """一次项目巡查执行请求（控制面生成并写入沙箱）。"""

    project_id: int
    project_name: str
    goal: str = ""
    runtime_engine: str = "builtin"
    patrol_config: dict[str, Any] = {}
    output_spec: dict[str, Any] = {}
    knowledge_context: str = ""
    knowledge_mounts: list[str] = Field(default_factory=list)
    plugin_mounts: list[int] = Field(default_factory=list)
    dry_run: bool = False
    observations: list[dict[str, Any]] | None = None


class StandbyInvokeRequest(BaseModel):
    """一次守候模式外部调用请求（POST /api/projects/{id}/invoke）。"""

    input: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    context: str = ""


STANDBY_SYSTEM_PROMPT = """你是项目「守候模式」AI Agent，按项目目标处理外部系统实时提交的请求。
你会收到调用方的 input（文本指令 / 问题）、payload（结构化业务数据）与 context（补充背景），以及项目目标。
当项目挂载了知识库时，你只会看到一份轻量参考清单（文档路径 + 20-80 字简介），不会自动看到全文；
请根据简介判断相关性后，使用 list_mounted_knowledge / search_mounted_knowledge / read_knowledge_file 工具按需读取具体文档，再下结论。
当项目挂载了插件技能时，你也只会看到一份轻量插件技能清单；请按需使用 list_mounted_plugins / read_plugin_skill / run_mounted_plugin 工具读取 Skill 文档并执行挂载插件，不要臆造其输出。
请直接给出清晰、可执行的结果，使用与调用方一致的语言回答。"""


@dataclass
class _StandbyDeps:
    knowledge_store: KnowledgeStore | None = None
    knowledge_mounts: list[str] = field(default_factory=list)
    plugin_store: PluginStore | None = None
    plugin_mounts: list[int] = field(default_factory=list)


def _build_standby_prompt(
    project: ProjectRecord,
    req: StandbyInvokeRequest,
    *,
    knowledge_manifest: str = "",
    plugin_manifest: str = "",
) -> str:
    payload_json = json.dumps(req.payload or {}, ensure_ascii=False, indent=2)
    sections = [
        f"项目名称：{project.name}",
    ]
    if (project.goal or "").strip():
        sections.append(f"项目目标：{project.goal.strip()}")
    sections.append(f"===== INPUT =====\n{(req.input or '').strip()}")
    sections.append(f"===== PAYLOAD (JSON) =====\n{payload_json}")
    if (req.context or "").strip():
        sections.append(f"===== CONTEXT =====\n{req.context.strip()}")
    if knowledge_manifest.strip():
        sections.append(
            "===== 项目挂载知识库参考清单（仅路径 / 标题 / 简介，未展开全文；"
            "请按需调用知识工具或读取工作区 knowledge/ 目录）=====\n"
            f"{knowledge_manifest.strip()}"
        )
    if plugin_manifest.strip():
        sections.append(
            "===== 项目挂载插件技能参考清单（请按需调用插件工具或读取工作区 skills/ 目录）=====\n"
            f"{plugin_manifest.strip()}"
        )
    return "\n\n".join(sections)


async def _run_builtin_standby(
    model_cfg: ModelConfig,
    project: ProjectRecord,
    req: StandbyInvokeRequest,
    deps: _StandbyDeps,
    *,
    knowledge_manifest: str,
    plugin_manifest: str,
    timeout_seconds: float,
) -> str:
    agent: Agent[_StandbyDeps, str] = Agent(
        model=build_chat_model(
            api_key=model_cfg.openai_api_key,
            base_url=model_cfg.openai_base_url,
            model=model_cfg.openai_model,
            timeout_seconds=timeout_seconds,
        ),
        deps_type=_StandbyDeps,
        output_type=str,
        instructions=STANDBY_SYSTEM_PROMPT,
        retries=1,
        model_settings={"temperature": 0.1},
    )
    register_knowledge_tools(agent)
    register_plugin_skill_tools(
        agent,
        get_store=lambda ctx: ctx.deps.plugin_store,
        get_mounts=lambda ctx: ctx.deps.plugin_mounts,
    )
    prompt = _build_standby_prompt(
        project,
        req,
        knowledge_manifest=knowledge_manifest,
        plugin_manifest=plugin_manifest,
    )
    result = await agent.run(prompt, deps=deps)
    return str(result.output or "").strip()


async def _run_cli_standby(
    settings: AppSettings,
    model_cfg: ModelConfig,
    project: ProjectRecord,
    req: StandbyInvokeRequest,
    engine: str,
    *,
    knowledge_store: KnowledgeStore | None,
    plugin_store: PluginStore | None,
    knowledge_manifest: str,
    plugin_manifest: str,
) -> str:
    model = _cli_model(settings, engine)
    if engine == "codex":
        base_url = model_cfg.openai_base_url
        api_key = model_cfg.openai_api_key
        wire_api = model_cfg.codex_wire_api
    else:
        base_url = model_cfg.anthropic_base_url
        api_key = model_cfg.effective_anthropic_token
        wire_api = "responses"
    cli_engine = create_cli_engine(
        engine,
        model=model,
        timeout_seconds=settings.engine_timeout_seconds,
        base_url=base_url,
        api_key=api_key,
        wire_api=wire_api,
    )
    prompt = _build_standby_prompt(
        project,
        req,
        knowledge_manifest=knowledge_manifest,
        plugin_manifest=plugin_manifest,
    )
    with tempfile.TemporaryDirectory(prefix=f"inno-scout-standby-{project.id}-") as tmp:
        workdir = Path(tmp)
        if knowledge_store is not None and project.knowledge_mounts:
            try:
                knowledge_store.materialize_mounted_workspace(
                    project.knowledge_mounts, workdir / "knowledge"
                )
            except Exception:  # noqa: BLE001 - 物化失败不阻断主流程
                pass
        if plugin_store is not None and project.plugin_mounts:
            try:
                materialize_mounted_skills(
                    plugin_store, project.plugin_mounts, workdir / "skills"
                )
            except Exception:  # noqa: BLE001 - 物化失败不阻断主流程
                pass
        result = await cli_engine.run(prompt=prompt, workspace=workdir)
    if not result.ok:
        raise RuntimeError(result.error or f"{engine} 引擎执行失败")
    return (result.raw_text or result.final_message or "").strip()


async def execute_standby_invocation(
    settings: AppSettings,
    project: ProjectRecord,
    req: StandbyInvokeRequest,
    *,
    knowledge_store: KnowledgeStore | None = None,
    plugin_store: PluginStore | None = None,
    mock_ai: bool = False,
) -> dict[str, Any]:
    """执行一次守候模式（standby）外部调用，返回结构化结果字典。"""
    started = time.perf_counter()
    engine = (project.runtime_engine or "builtin").strip() or "builtin"
    if engine not in VALID_RUNTIME_ENGINES:
        raise ValueError(f"未知的执行引擎: {engine}")

    model_store = ModelConfigStore(settings.state_db_path)
    model_cfg = model_store.resolve(settings)
    effective_settings = model_store.apply_to_settings(settings, model_cfg)

    if knowledge_store is None:
        knowledge_store = KnowledgeStore(settings.state_db_path.parent / "knowledge")
    if plugin_store is None:
        plugin_store = PluginStore(
            settings.state_db_path,
            master_secret=settings.internal_api_token or settings.admin_password,
        )

    knowledge_mounts = list(project.knowledge_mounts or [])
    plugin_mounts = list(project.plugin_mounts or [])

    knowledge_refs: list[dict[str, Any]] = []
    knowledge_manifest = ""
    if knowledge_mounts:
        try:
            summary = knowledge_store.resolve_mounts(knowledge_mounts)
            knowledge_manifest = summary.context_markdown
            knowledge_refs = [
                {
                    "path": ref.path,
                    "title": ref.title,
                    "description": ref.description,
                    "has_ai_analysis": ref.has_ai_analysis,
                }
                for ref in summary.references
            ]
        except Exception:  # noqa: BLE001 - 清单生成失败时优雅降级为空
            knowledge_manifest = ""

    mounted_plugins: list[dict[str, Any]] = []
    plugin_manifest = ""
    if plugin_mounts:
        try:
            plugins = resolve_mounted_plugins(plugin_store, plugin_mounts)
            plugin_manifest = build_plugin_skill_manifest(plugins)
            mounted_plugins = [
                {
                    "slug": p.slug,
                    "name": p.name,
                    "runtime": p.runtime.value,
                    "description": p.description,
                }
                for p in plugins
            ]
        except Exception:  # noqa: BLE001 - 清单生成失败时优雅降级为空
            plugin_manifest = ""

    if engine == "claude_code":
        has_api_key = bool(model_cfg.effective_anthropic_token.strip())
    else:
        has_api_key = bool(model_cfg.openai_api_key.strip())

    if mock_ai or not has_api_key:
        summary_text = (
            f"[守候模拟] 项目「{project.name}」收到调用请求"
            f"（引擎 {engine}，MOCK 模式未调用真实模型）"
        )
        output_text = json.dumps(
            {
                "project": project.name,
                "goal": project.goal,
                "engine": engine,
                "input": req.input,
                "payload": req.payload,
                "context": req.context,
                "note": "MOCK_AI 模式或未配置模型 API Key，返回模拟结果",
            },
            ensure_ascii=False,
            indent=2,
        )
        return {
            "ok": True,
            "project_id": project.id,
            "engine_used": engine,
            "summary": summary_text,
            "output": output_text,
            "mounted_knowledge": knowledge_refs,
            "mounted_plugins": mounted_plugins,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }

    if engine == "builtin":
        deps = _StandbyDeps(
            knowledge_store=knowledge_store if knowledge_mounts else None,
            knowledge_mounts=knowledge_mounts,
            plugin_store=plugin_store if plugin_mounts else None,
            plugin_mounts=plugin_mounts,
        )
        output_text = await _run_builtin_standby(
            model_cfg,
            project,
            req,
            deps,
            knowledge_manifest=knowledge_manifest,
            plugin_manifest=plugin_manifest,
            timeout_seconds=effective_settings.llm_timeout_seconds,
        )
    else:
        output_text = await _run_cli_standby(
            effective_settings,
            model_cfg,
            project,
            req,
            engine,
            knowledge_store=knowledge_store,
            plugin_store=plugin_store,
            knowledge_manifest=knowledge_manifest,
            plugin_manifest=plugin_manifest,
        )

    first_line = next((line.strip() for line in output_text.splitlines() if line.strip()), "")
    summary_text = first_line[:200] or f"项目「{project.name}」守候调用已完成"
    return {
        "ok": True,
        "project_id": project.id,
        "engine_used": engine,
        "summary": summary_text,
        "output": output_text,
        "mounted_knowledge": knowledge_refs,
        "mounted_plugins": mounted_plugins,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def detect_sandbox_volume(mount_target: str = "/app/data") -> str:
    """从 /proc/self/mountinfo 推断 mount_target 挂载的 Docker 命名卷。

    容器内 /app/data 由 compose 命名卷（如 inno-scout_scout_data）挂载时，
    mountinfo 的挂载源会包含 /volumes/<卷名>/_data；识别出卷名后，
    控制面拉起沙箱容器时可直接挂同一个卷。
    """
    try:
        for line in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) <= 9 or parts[4] != mount_target:
                continue
            try:
                dash = parts.index("-")
            except ValueError:
                continue
            source = parts[dash + 2] if len(parts) > dash + 2 else ""
            if "/volumes/" in source:
                tail = source.split("/volumes/", 1)[1]
                return tail.split("/", 1)[0]
    except Exception:  # noqa: BLE001
        pass
    return ""


def _build_builtin_analyzer(settings: AppSettings, *, mock_ai: bool) -> BaseAnalyzer:
    if mock_ai or not settings.llm_api_key.strip():
        return MockAnalyzer()
    return OpenAIAnalyzer(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )


async def _collect_observations(config: PatrolConfig) -> list[Observation]:
    tasks = [
        collector.collect(target, config.defaults)
        for target in config.services
        for collector in DEFAULT_COLLECTORS
    ]
    if not tasks:
        return []
    results = await asyncio.gather(*tasks)
    observations: list[Observation] = []
    for batch in results:
        observations.extend(batch)
    return observations


def _cli_model(settings: AppSettings, engine: str) -> str:
    if engine == "codex":
        return settings.codex_model.strip()
    if engine == "claude_code":
        return settings.claude_model.strip()
    return ""


def _build_cli_prompt(
    req: ProjectSandboxRequest,
    observations: list[Observation],
    name: str,
) -> str:
    observations_json = json.dumps(
        [o.model_dump(mode="json") for o in observations], ensure_ascii=False, indent=2
    )
    knowledge = (req.knowledge_context or "").strip()
    knowledge_section = ""
    if knowledge:
        knowledge_section = (
            "\n\n===== KNOWLEDGE INDEX (lightweight manifest) =====\n"
            f"{knowledge}\n"
            "提示：当前工作区 knowledge/ 目录已物化挂载文档："
            "knowledge/INDEX.md 为索引，knowledge/ai/<path> 为 AI 提炼分析，"
            "knowledge/files/<path> 为原文件完整 Markdown；请按需自行读取相关文件，不要臆造。"
        )
    skills_section = ""
    if req.plugin_mounts:
        skills_section = (
            "\n\n===== MOUNTED SKILLS (lightweight manifest) =====\n"
            "当前工作区 skills/ 目录已物化挂载插件技能：skills/INDEX.md 为轻量索引，"
            "skills/<slug>/SKILL.md 为技能说明与 I/O 契约，"
            "skills/<slug>/run.py（或 run.sh）可从 stdin 读取 JSON payload 并执行脚本；"
            "请按需读取并调用，未挂载的 slug 不可用。"
        )
    goal_section = f"\n项目目标：{req.goal}" if req.goal.strip() else ""
    return (
        "你是资深 SRE 与应用安全工程师，请根据以下服务巡查观测数据与项目知识库，"
        "综合研判服务健康与安全状况，输出结构化的 PatrolReport JSON。\n"
        "要求：\n"
        "- overall_severity 取值仅限 ok / info / warning / critical；\n"
        "- executive_summary 为中文摘要；\n"
        "- findings 为数组，每条包含 service、category（health 或 security）、"
        "severity（ok / info / warning / critical）、title、description、evidence（字符串数组）、"
        "recommendation；\n"
        "- patrol_name 固定为项目名称。\n\n"
        f"项目名称：{name}{goal_section}\n\n"
        f"===== OBSERVATIONS =====\n{observations_json}"
        f"{knowledge_section}{skills_section}"
    )


async def _run_cli_engine(
    settings: AppSettings,
    req: ProjectSandboxRequest,
    observations: list[Observation],
    engine: str,
    name: str,
    model_cfg: ModelConfig,
    *,
    knowledge_store: KnowledgeStore | None = None,
    plugin_store: PluginStore | None = None,
) -> PatrolReport:
    schema = PatrolReport.model_json_schema()
    model = _cli_model(settings, engine)
    if engine == "codex":
        base_url = model_cfg.openai_base_url
        api_key = model_cfg.openai_api_key
        wire_api = model_cfg.codex_wire_api
    else:
        base_url = model_cfg.anthropic_base_url
        api_key = model_cfg.effective_anthropic_token
        wire_api = "responses"
    cli_engine = create_cli_engine(
        engine,
        model=model,
        timeout_seconds=settings.engine_timeout_seconds,
        base_url=base_url,
        api_key=api_key,
        wire_api=wire_api,
    )
    with tempfile.TemporaryDirectory(prefix=f"inno-scout-project-{req.project_id}-") as tmp:
        workdir = Path(tmp)
        (workdir / "OBSERVATIONS.json").write_text(
            json.dumps(
                [o.model_dump(mode="json") for o in observations],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        knowledge = (req.knowledge_context or "").strip()
        if knowledge:
            (workdir / "KNOWLEDGE.md").write_text(knowledge, encoding="utf-8")
        if knowledge_store is not None and req.knowledge_mounts:
            try:
                knowledge_store.materialize_mounted_workspace(
                    req.knowledge_mounts, workdir / "knowledge"
                )
            except Exception:  # noqa: BLE001 - 物化失败不阻断主流程
                pass
        if plugin_store is not None and req.plugin_mounts:
            try:
                materialize_mounted_skills(
                    plugin_store, req.plugin_mounts, workdir / "skills"
                )
            except Exception:  # noqa: BLE001 - 物化失败不阻断主流程
                pass
        (workdir / "OUTPUT_SCHEMA.json").write_text(
            json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        prompt = (
            _build_cli_prompt(req, observations, name)
            if engine == "codex"
            else CLI_PROMPT
        )
        result = await cli_engine.run_structured(
            prompt=prompt,
            workdir=workdir,
            output_schema=schema,
        )

    if not result.ok or result.structured is None:
        raise RuntimeError(result.error or f"{engine} 引擎未返回结构化结果")

    payload = dict(result.structured)
    payload.setdefault("patrol_name", name)
    payload.setdefault("analyzer_name", engine)
    if not payload.get("analyzer_name"):
        payload["analyzer_name"] = engine
    return PatrolReport.model_validate(payload)


async def execute_project_analysis(
    settings: AppSettings,
    req: ProjectSandboxRequest,
    *,
    mock_ai: bool = False,
    knowledge_root: Path | None = None,
) -> PatrolReport:
    """执行一次项目巡查分析（内置多引擎 / codex / claude_code）。"""
    config = PatrolConfig.model_validate(req.patrol_config or {})
    name = req.project_name.strip() or config.patrol_name
    config.patrol_name = name
    engine = (req.runtime_engine or "builtin").strip() or "builtin"
    if engine not in VALID_RUNTIME_ENGINES:
        raise ValueError(f"未知的执行引擎: {engine}")

    # 统一模型配置（SQLite，含加密密钥）：动态叠加到 settings，进程内与沙箱一致生效
    model_store = ModelConfigStore(settings.state_db_path)
    model_cfg = model_store.resolve(settings)
    effective_settings = model_store.apply_to_settings(settings, model_cfg)

    # 知识库：默认位于 state_db 同级的 knowledge/（沙箱内为 data_root/knowledge）
    store_root = Path(knowledge_root) if knowledge_root is not None else (
        settings.state_db_path.parent / "knowledge"
    )
    knowledge_store = KnowledgeStore(store_root)
    knowledge_mounts = list(req.knowledge_mounts or [])
    knowledge_context = (req.knowledge_context or "").strip()
    if not knowledge_context and knowledge_mounts:
        try:
            knowledge_context = knowledge_store.resolve_mounts(knowledge_mounts).context_markdown
        except Exception:  # noqa: BLE001 - 解析失败时优雅降级为空
            knowledge_context = ""

    # 插件技能：默认位于同一 SQLite 状态库（与 Web 控制面共享 master secret）
    plugin_store = PluginStore(
        settings.state_db_path,
        master_secret=settings.internal_api_token or settings.admin_password,
    )
    plugin_mounts = list(req.plugin_mounts or [])
    plugin_manifest = ""
    if plugin_mounts:
        try:
            plugin_manifest = build_plugin_skill_manifest(
                resolve_mounted_plugins(plugin_store, plugin_mounts)
            )
        except Exception:  # noqa: BLE001 - 清单生成失败时优雅降级为空
            plugin_manifest = ""
    extra_context = knowledge_context
    if plugin_manifest:
        extra_context = (
            f"{knowledge_context}\n\n{plugin_manifest}" if knowledge_context else plugin_manifest
        )

    if req.observations is not None:
        observations = [Observation.model_validate(item) for item in req.observations]
    else:
        observations = await _collect_observations(config)

    if engine == "builtin" or mock_ai:
        analyzer = _build_builtin_analyzer(effective_settings, mock_ai=mock_ai)
        report = await analyzer.analyze(
            name,
            observations,
            extra_context=extra_context,
            knowledge_store=knowledge_store if knowledge_mounts else None,
            knowledge_mounts=knowledge_mounts,
            plugin_store=plugin_store if plugin_mounts else None,
            plugin_mounts=plugin_mounts,
        )
        if engine != "builtin":
            report = report.model_copy(
                update={
                    "analyzer_name": f"{report.analyzer_name} ({engine} offline fallback)",
                    "executive_summary": (
                        f"{report.executive_summary}\n\n"
                        f"[{engine} 引擎在 MOCK_AI 模式下回退为内置分析器]"
                    ),
                }
            )
        return report

    try:
        return await _run_cli_engine(
            effective_settings,
            req,
            observations,
            engine,
            name,
            model_cfg,
            knowledge_store=knowledge_store,
            plugin_store=plugin_store,
        )
    except Exception as exc:  # noqa: BLE001 - CLI 失败时优雅降级到内置分析器
        fallback = _build_builtin_analyzer(effective_settings, mock_ai=mock_ai)
        report = await fallback.analyze(
            name,
            observations,
            extra_context=extra_context,
            knowledge_store=knowledge_store if knowledge_mounts else None,
            knowledge_mounts=knowledge_mounts,
            plugin_store=plugin_store if plugin_mounts else None,
            plugin_mounts=plugin_mounts,
        )
        note = f"[{engine} 引擎执行失败，已回退为内置分析器：{str(exc)[:300]}]"
        return report.model_copy(
            update={
                "executive_summary": f"{report.executive_summary}\n\n{note}",
            }
        )


def run_project_sandbox_job(
    *,
    request_path: Path,
    result_path: Path,
    data_root: Path,
) -> int:
    """在独立沙箱容器内执行一次项目巡查分析，并将结果写入 result_path。

    请求 JSON（控制面写入）: ProjectSandboxRequest
    结果 JSON（沙箱写出）: {ok: true, report: {...}} 或 {ok: false, error: "..."}
    """
    request_path = Path(request_path)
    result_path = Path(result_path)
    data_path = Path(data_root)
    try:
        request = ProjectSandboxRequest.model_validate(
            json.loads(request_path.read_text(encoding="utf-8"))
        )
        settings = AppSettings()
        # 容器内共享卷 /app/data 上即存在控制面的 scout_state.db（含统一模型配置）
        if not settings.state_db_path.exists():
            settings = settings.model_copy(
                update={"state_db_path": data_path / "scout_state.db"}
            )
        report = asyncio.run(
            execute_project_analysis(
                settings,
                request,
                mock_ai=settings.mock_ai,
                knowledge_root=data_path / "knowledge",
            )
        )
        payload: dict[str, Any] = {
            "ok": True,
            "report": report.model_dump(mode="json"),
        }
        result_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return 0
    except Exception as exc:  # noqa: BLE001
        try:
            result_path.write_text(
                json.dumps({"ok": False, "error": str(exc)[:2000]}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            pass
        return 1


class ProjectSandboxExecutor:
    """项目巡查执行器：docker 一次性沙箱容器 / 进程内执行。

    sandbox 模式（auto/docker）：每个项目巡查任务在独立的一次性 Docker 沙箱容器内执行
    `inno-scout project-sandbox` 子命令；不可用时退化为进程内 asyncio 执行。
    """

    def __init__(
        self,
        settings: AppSettings,
        *,
        mock_ai: bool = False,
        data_root: Path | None = None,
    ) -> None:
        self.settings = settings
        self.mock_ai = mock_ai
        self.data_root = Path(data_root or settings.state_db_path.parent).resolve()
        self._docker_ready: bool | None = None

    # --- sandbox backend ---

    def resolve_sandbox_volume(self) -> str:
        configured = (self.settings.sandbox_volume or "").strip()
        if configured:
            return configured
        detected = detect_sandbox_volume()
        if detected:
            return detected
        return os.environ.get("SANDBOX_VOLUME", "").strip()

    def sandbox_image(self) -> str:
        image = (self.settings.sandbox_image or "").strip()
        return image or os.environ.get("SANDBOX_IMAGE", "").strip() or "inno-scout:latest"

    def docker_sandbox_ready(self) -> bool:
        """Docker 沙箱是否可用：docker CLI 存在 + daemon 可达 + 能确定共享卷。"""
        if self._docker_ready is not None:
            return self._docker_ready
        ok = False
        if shutil.which("docker") and self.resolve_sandbox_volume():
            try:
                proc = subprocess.run(
                    ["docker", "info", "--format", "{{.ServerVersion}}"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                ok = proc.returncode == 0 and bool((proc.stdout or "").strip())
            except Exception:  # noqa: BLE001
                ok = False
        self._docker_ready = ok
        return ok

    def sandbox_backend(self) -> str:
        """解析当前应使用的沙箱后端：'docker'（独立容器）或 'process'（进程内）。"""
        mode = (self.settings.sandbox_mode or "auto").strip().lower()
        if mode == "process":
            return "process"
        if mode == "docker":
            if not self.docker_sandbox_ready():
                raise RuntimeError(
                    "SANDBOX_MODE=docker，但 Docker 不可用或无法确定共享卷"
                    "（需挂载 /var/run/docker.sock 且设置 SANDBOX_VOLUME）"
                )
            return "docker"
        return "docker" if self.docker_sandbox_ready() else "process"

    def sandbox_status(self) -> dict[str, Any]:
        """供 API 展示当前沙箱后端/并发配置（不抛异常）。"""
        mode = (self.settings.sandbox_mode or "auto").strip().lower() or "auto"
        try:
            backend = self.sandbox_backend()
        except Exception:  # noqa: BLE001
            backend = "process"
        return {
            "mode": mode,
            "backend": backend,
            "max_concurrency": max(1, int(self.settings.sandbox_max_concurrent)),
            "volume": self.resolve_sandbox_volume(),
            "image": self.sandbox_image(),
        }

    def _sandbox_env_args(self) -> list[str]:
        args: list[str] = []
        for key in _SANDBOX_ENV_KEYS:
            if key == "MOCK_AI" and self.mock_ai:
                continue
            value = os.environ.get(key)
            if value:
                args += ["-e", f"{key}={value}"]
        if self.mock_ai:
            args += ["-e", "MOCK_AI=true"]
        return args

    def build_docker_sandbox_command(
        self,
        *,
        project_id: int,
        request_rel: str,
        result_rel: str,
        container_name: str,
    ) -> list[str]:
        """构造一次性沙箱容器（docker run）命令。"""
        volume = self.resolve_sandbox_volume()
        cmd: list[str] = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--label",
            "inno-scout.sandbox=true",
            "--label",
            f"inno-scout.project-id={project_id}",
            "--add-host",
            "host.docker.internal:host-gateway",
            "-v",
            f"{volume}:/app/data",
            *self._sandbox_env_args(),
        ]
        memory = (self.settings.sandbox_memory or "").strip()
        if memory:
            cmd += ["--memory", memory]
        cpus = (self.settings.sandbox_cpus or "").strip()
        if cpus:
            cmd += ["--cpus", cpus]
        cmd += [
            self.sandbox_image(),
            "project-sandbox",
            "--data-root",
            "/app/data",
            "--request",
            f"/app/data/{request_rel}",
            "--result",
            f"/app/data/{result_rel}",
        ]
        return cmd

    async def _execute_in_docker_sandbox(
        self, req: ProjectSandboxRequest
    ) -> PatrolReport:
        sandbox_dir = self.data_root / ".sandbox"
        sandbox_dir.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex[:8]
        request_rel = f".sandbox/project-{req.project_id}-{token}.request.json"
        result_rel = f".sandbox/project-{req.project_id}-{token}.result.json"
        request_path = self.data_root / request_rel
        result_path = self.data_root / result_rel
        request_path.write_text(
            json.dumps(req.model_dump(mode="json"), ensure_ascii=False),
            encoding="utf-8",
        )
        result_path.unlink(missing_ok=True)

        container_name = f"inno-scout-proj-{req.project_id}-{token}"
        cmd = self.build_docker_sandbox_command(
            project_id=req.project_id,
            request_rel=request_rel,
            result_rel=result_rel,
            container_name=container_name,
        )
        timeout_seconds = float(self.settings.sandbox_timeout_seconds)
        res = await run_cli_process(cmd, timeout_seconds=timeout_seconds)
        if res.timed_out:
            with contextlib.suppress(Exception):
                await run_cli_process(
                    ["docker", "rm", "-f", container_name], timeout_seconds=15
                )
            raise RuntimeError(f"沙箱容器超时（>{timeout_seconds:.0f}s）已强制终止")

        payload: dict[str, Any] | None = None
        if result_path.exists():
            try:
                payload = json.loads(result_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = None
        if payload is None:
            detail = (res.stderr or res.stdout or "").strip()[-500:]
            raise RuntimeError(f"沙箱容器未产出结果（exit {res.exit_code}）：{detail}")
        if not payload.get("ok"):
            raise RuntimeError(str(payload.get("error") or "沙箱容器执行失败")[:1500])
        return PatrolReport.model_validate(payload["report"])

    async def execute(
        self, req: ProjectSandboxRequest, slot: str = "process"
    ) -> PatrolReport:
        """执行一个项目巡查任务（由 ProjectSandboxScheduler 的某个槽位调用）。"""
        backend = self.sandbox_backend()
        if backend == "docker":
            return await self._execute_in_docker_sandbox(req)
        return await execute_project_analysis(self.settings, req, mock_ai=self.mock_ai)


class _QueueItem:
    __slots__ = ("project_id", "fn", "future")

    def __init__(
        self,
        project_id: int,
        fn: Callable[[str], Awaitable[Any]],
        future: asyncio.Future[Any],
    ) -> None:
        self.project_id = project_id
        self.fn = fn
        self.future = future


class ProjectSandboxScheduler:
    """项目巡查沙箱队列：FIFO 排队 + 最多 max_concurrency 个沙箱并行（X 个槽位轮转）。

    每个 worker 对应一个"沙箱槽位"（slot: sandbox-1 … sandbox-X）；同一时刻最多 X 个
    项目巡查在执行（docker 沙箱模式下即为最多 X 个沙箱容器同时在跑）。
    """

    def __init__(self, executor: ProjectSandboxExecutor, *, max_concurrency: int = 2) -> None:
        self.executor = executor
        self.max_concurrency = max(1, int(max_concurrency))
        self._queue: asyncio.Queue[_QueueItem | None] = asyncio.Queue()
        self._workers: list[asyncio.Task[Any]] = []
        self._queued_ids: list[int] = []
        self._running: list[tuple[int, str]] = []
        self._started = False

    # --- lifecycle ---

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        for index in range(self.max_concurrency):
            slot = f"sandbox-{index + 1}"
            self._workers.append(
                asyncio.create_task(self._worker(slot), name=f"project-{slot}")
            )

    async def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        for task in self._workers:
            task.cancel()
        for task in self._workers:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._workers.clear()
        while not self._queue.empty():
            item = self._queue.get_nowait()
            if item is not None and not item.future.done():
                item.future.cancel()
            self._queue.task_done()
        self._queued_ids.clear()
        self._running.clear()

    # --- queue ops ---

    def enqueue(
        self,
        project_id: int,
        fn: Callable[[str], Awaitable[Any]],
    ) -> asyncio.Future[Any]:
        """入队一个项目巡查任务，返回可 await 的 Future 句柄。"""
        if not self._started:
            self.start()
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        self._queued_ids.append(project_id)
        self._queue.put_nowait(_QueueItem(project_id, fn, future))
        return future

    def snapshot(self) -> dict[str, Any]:
        status = self.executor.sandbox_status()
        return {
            "max_concurrency": self.max_concurrency,
            "running": [
                {"project_id": project_id, "slot": slot}
                for project_id, slot in self._running
            ],
            "queued": list(self._queued_ids),
            "idle_slots": max(0, self.max_concurrency - len(self._running)),
            "backend": status["backend"],
            "docker_ready": self.executor.docker_sandbox_ready(),
        }

    # --- worker ---

    async def _worker(self, slot: str) -> None:
        while True:
            item = await self._queue.get()
            try:
                if item is None:
                    return
                with contextlib.suppress(ValueError):
                    self._queued_ids.remove(item.project_id)
                self._running.append((item.project_id, slot))
                try:
                    result = await item.fn(slot)
                except Exception as exc:  # noqa: BLE001
                    if not item.future.done():
                        item.future.set_exception(exc)
                else:
                    if not item.future.done():
                        item.future.set_result(result)
                finally:
                    with contextlib.suppress(ValueError):
                        self._running.remove((item.project_id, slot))
            finally:
                self._queue.task_done()
