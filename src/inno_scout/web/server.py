from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import mimetypes
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from inno_scout.ai import (
    ModelConfig,
    ModelConfigStore,
    ModelConfigUpdate,
)
from inno_scout.analyzer import BaseAnalyzer, MockAnalyzer, OpenAIAnalyzer
from inno_scout.auth import AuthError, AuthService, UserInfo
from inno_scout.collectors import DEFAULT_COLLECTORS
from inno_scout.config import AppSettings, PatrolConfig, load_patrol_config
from inno_scout.engines import CLI_ENGINE_KINDS, probe_engine
from inno_scout.knowledge import (
    KnowledgeExtractor,
    KnowledgeStore,
    convert_to_original_markdown,
    generate_ai_analysis_with_engine,
    is_supported_filename,
)
from inno_scout.models import Observation
from inno_scout.notifiers import BaseNotifier, FeishuNotifier, WebhookNotifier
from inno_scout.plugins import (
    PluginChatRequest,
    PluginRuntime,
    PluginStore,
    chat_build_plugin,
    execute_plugin,
    list_configured_chat_engines,
    probe_runtime_env,
)
from inno_scout.projects import (
    VALID_RUNTIME_ENGINES,
    NotificationConfig,
    ProjectPlan,
    ProjectPlanner,
    ProjectRecord,
    ProjectSandboxExecutor,
    ProjectSandboxRequest,
    ProjectSandboxScheduler,
    ProjectStatus,
    ProjectStore,
    SessionRecord,
    SessionStore,
    execute_session_turn,
)
from inno_scout.runner import PatrolRunner
from inno_scout.runners import RunnerRecord, RunnerStore, RunnerTaskStatus
from inno_scout.state import StateStore


class TriggerPatrolRequest(BaseModel):
    dry_run: bool | None = None
    notify_on_ok: bool = False


def _decode_base64_content(content_base64: str) -> bytes:
    """解码上传内容（支持 data URL 前缀与带空白换行的 base64）。"""
    raw = (content_base64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    raw = "".join(raw.split())
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("content_base64 不是合法的 base64 内容") from exc


class KnowledgeFolderRequest(BaseModel):
    path: str


class KnowledgeFolderRenameRequest(BaseModel):
    old_path: str
    new_path: str


class KnowledgeSaveNoteRequest(BaseModel):
    path: str
    content: str = ""
    new_path: str | None = None


class KnowledgeMoveNoteRequest(BaseModel):
    old_path: str
    target_folder: str = ""
    new_name: str = ""


class KnowledgeAiAnalysisRequest(BaseModel):
    path: str
    content: str = ""


class KnowledgeExtractRequest(BaseModel):
    filename: str = ""
    content_base64: str = ""
    raw_text: str = ""
    folder: str = ""
    hint: str = ""
    use_ai: bool = True
    target_name: str = ""


class KnowledgeRefineRequest(BaseModel):
    path: str
    hint: str = ""


class KnowledgePreviewContextRequest(BaseModel):
    mounts: list[str] = Field(default_factory=list)


def _knowledge_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, FileExistsError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


class LoginRequest(BaseModel):
    username: str
    password: str


class Verify2FARequest(BaseModel):
    challenge_token: str
    code: str


class Enable2FARequest(BaseModel):
    code: str


class Disable2FARequest(BaseModel):
    password: str
    code: str = ""


class CreateProjectRequest(BaseModel):
    name: str
    role: str = "ops_patrol"
    goal: str = ""
    knowledge_mounts: list[str] = Field(default_factory=list)
    plugin_mounts: list[int] = Field(default_factory=list)
    runtime_engine: str = "builtin"
    execution_mode: Literal["patrol", "standby"] = "patrol"


class UpdateProjectRequest(BaseModel):
    name: str | None = None
    goal: str | None = None
    knowledge_mounts: list[str] | None = None
    plugin_mounts: list[int] | None = None
    runtime_engine: str | None = None
    execution_mode: Literal["patrol", "standby"] | None = None


class IntakeGenerateRequest(BaseModel):
    goal: str


class PlanGenerateRequest(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)


class PlanUpdateRequest(BaseModel):
    plan: ProjectPlan
    notification: NotificationConfig | None = None
    knowledge_mounts: list[str] | None = None
    runner_id: int | None = None
    update_runner: bool = False


class CreateRunnerRequest(BaseModel):
    name: str
    description: str = ""


class RunnerHeartbeatRequest(BaseModel):
    hostname: str = ""
    version: str = ""
    capabilities: list[str] = Field(default_factory=list)


class RunnerReportRequest(BaseModel):
    observations: list[Observation] = Field(default_factory=list)
    error: str | None = None


class CreatePluginRequest(BaseModel):
    name: str
    slug: str = ""
    description: str = ""
    runtime: PluginRuntime = PluginRuntime.PYTHON
    plugin_md: str = ""
    script_code: str = ""
    timeout_seconds: int = 30


class UpdatePluginRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    runtime: PluginRuntime | None = None
    enabled: bool | None = None
    plugin_md: str | None = None
    script_code: str | None = None
    timeout_seconds: int | None = None


class UpsertPluginSecretRequest(BaseModel):
    key_name: str
    value: str
    is_secret: bool = True
    description: str = ""


class TestPluginRequest(BaseModel):
    input_payload: dict[str, Any] = Field(default_factory=dict)


class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "member"
    display_name: str = ""


class UpdateUserRequest(BaseModel):
    display_name: str | None = None
    role: str | None = None
    is_active: bool | None = None


class ResetPasswordRequest(BaseModel):
    new_password: str


class ModelTestRequest(BaseModel):
    target: Literal["openai", "anthropic"]
    base_url: str = ""
    api_key: str = ""
    model: str = ""


def _build_notifiers_from_config(
    notif: NotificationConfig,
    fallback_settings: AppSettings,
) -> list[BaseNotifier]:
    feishu_url = notif.feishu_webhook_url.strip() or fallback_settings.feishu_webhook_url.strip()
    feishu_secret = notif.feishu_webhook_secret.strip() or fallback_settings.feishu_webhook_secret.strip()
    generic_url = notif.generic_webhook_url.strip() or fallback_settings.generic_webhook_url.strip()
    generic_token = notif.generic_webhook_token.strip() or fallback_settings.generic_webhook_token.strip()

    notifiers: list[BaseNotifier] = []
    if feishu_url:
        notifiers.append(FeishuNotifier(webhook_url=feishu_url, secret=feishu_secret))
    if generic_url:
        notifiers.append(WebhookNotifier(url=generic_url, bearer_token=generic_token))
    return notifiers


def _build_notifiers(settings: AppSettings) -> list[BaseNotifier]:
    return _build_notifiers_from_config(NotificationConfig(), settings)


def _build_analyzer(settings: AppSettings, mock_ai: bool) -> BaseAnalyzer:
    if mock_ai or not settings.llm_api_key.strip():
        return MockAnalyzer()
    return OpenAIAnalyzer(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )


class _DynamicAnalyzer(BaseAnalyzer):
    """每次分析时按最新统一模型配置构建实际分析器（UI 保存后零重启生效）。"""

    def __init__(self, settings_provider: Any, *, mock_ai: bool = False) -> None:
        self._settings_provider = settings_provider
        self._mock_ai = mock_ai

    @property
    def name(self) -> str:
        settings = self._settings_provider()
        if self._mock_ai or not settings.llm_api_key.strip():
            return MockAnalyzer.name
        return f"pydantic-ai:{settings.llm_model}"

    async def analyze(
        self,
        patrol_name: str,
        observations: list[Observation],
        *,
        extra_context: str = "",
        knowledge_store: KnowledgeStore | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_store: object | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> Any:
        settings = self._settings_provider()
        analyzer = _build_analyzer(
            settings,
            mock_ai=self._mock_ai or not bool(settings.llm_api_key.strip()),
        )
        return await analyzer.analyze(
            patrol_name,
            observations,
            extra_context=extra_context,
            knowledge_store=knowledge_store,
            knowledge_mounts=knowledge_mounts,
            plugin_store=plugin_store,
            plugin_mounts=plugin_mounts,
        )


async def _probe_model_endpoint(
    req: ModelTestRequest,
    cfg: ModelConfig,
) -> dict[str, Any]:
    """对 OpenAI / Anthropic 兼容端点发起最小请求验证连通性。"""
    target = req.target
    if target == "openai":
        base_url = (req.base_url.strip() or cfg.openai_base_url).rstrip("/")
        api_key = req.api_key.strip() or cfg.openai_api_key
        model = req.model.strip() or cfg.openai_model
        url = f"{base_url}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 8,
        }
    else:
        base_url = (req.base_url.strip() or cfg.anthropic_base_url).rstrip("/")
        api_key = req.api_key.strip() or cfg.effective_anthropic_token
        model = req.model.strip() or cfg.effective_anthropic_model
        url = f"{base_url}/messages" if base_url.endswith("/v1") else f"{base_url}/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if api_key:
            headers["x-api-key"] = api_key
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model,
            "max_tokens": 8,
            "messages": [{"role": "user", "content": "ping"}],
        }

    if not base_url:
        return {
            "ok": False,
            "target": target,
            "status_code": 0,
            "latency_ms": 0,
            "model": model,
            "message": "未配置 Base URL",
        }

    t0 = time.perf_counter()
    ok = False
    status_code = 0
    message = ""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
        status_code = resp.status_code
        ok = 200 <= status_code < 300
        message = "连接成功" if ok else f"HTTP {status_code}: {resp.text[:300]}"
    except Exception as exc:  # noqa: BLE001 - 连接测试失败以结果对象返回
        message = str(exc)[:300]
    latency_ms = round((time.perf_counter() - t0) * 1000)
    return {
        "ok": ok,
        "target": target,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "model": model,
        "message": message,
    }


@dataclass
class ServerRuntime:
    config_path: Path
    interval_minutes: float
    dry_run: bool
    mock_ai: bool
    notify_on_ok: bool
    settings: AppSettings
    analyzer: BaseAnalyzer
    state_store: StateStore
    auth_service: AuthService
    project_store: ProjectStore
    session_store: SessionStore
    runner_store: RunnerStore
    plugin_store: PluginStore
    model_config_store: ModelConfigStore
    sandbox_executor: ProjectSandboxExecutor
    sandbox_scheduler: ProjectSandboxScheduler
    knowledge_store: KnowledgeStore
    knowledge_extractor: KnowledgeExtractor
    planner: ProjectPlanner
    runner: PatrolRunner
    lock: asyncio.Lock
    running_projects: set[int] = field(default_factory=set)
    is_running: bool = False
    last_error: str | None = None
    next_run_at: datetime | None = None

    def resolve_knowledge_context(self, mounts: list[str]) -> str:
        """把项目 / 任务挂载的知识库路径解析为 Markdown 上下文（失败时优雅降级为空）。"""
        if not mounts:
            return ""
        try:
            return self.knowledge_store.resolve_mounts(mounts).context_markdown
        except Exception:  # noqa: BLE001
            return ""

    def load_config_safe(self) -> PatrolConfig | None:
        try:
            return load_patrol_config(self.config_path)
        except Exception as exc:
            self.last_error = f"配置加载失败: {exc}"
            return None

    async def execute_patrol(
        self,
        *,
        dry_run: bool | None = None,
        notify_on_ok: bool | None = None,
    ) -> dict[str, Any]:
        if self.lock.locked():
            raise HTTPException(status_code=409, detail="巡查正在执行中，请稍候")

        async with self.lock:
            self.is_running = True
            self.last_error = None
            try:
                patrol_config = load_patrol_config(self.config_path)
                effective_dry_run = self.dry_run if dry_run is None else dry_run
                effective_notify_ok = (
                    self.notify_on_ok if notify_on_ok is None else notify_on_ok
                )
                outcome = await self.runner.run_once(
                    patrol_config,
                    dry_run=effective_dry_run,
                    notify_on_ok=effective_notify_ok,
                )
                latest = self.state_store.get_latest_run()
                return {
                    "run": latest,
                    "notified_count": len(outcome.notified_findings),
                    "suppressed_count": outcome.suppressed_count,
                    "notification_errors": outcome.notification_errors,
                }
            except Exception as exc:
                self.last_error = str(exc)
                raise
            finally:
                self.is_running = False

    async def execute_project_patrol(
        self,
        project: ProjectRecord,
        *,
        dry_run: bool | None = None,
        notify_on_ok: bool = False,
    ) -> dict[str, Any]:
        if project.plan is None:
            raise HTTPException(status_code=400, detail="该项目尚未完成 AI 行程规划")

        # 若项目绑定了远程 Target Runner，则入队等待该 Runner 在目标内网就地执行
        if project.runner_id is not None:
            target_runner = self.runner_store.get_runner(project.runner_id)
            if target_runner is None:
                raise HTTPException(status_code=400, detail="绑定的远程 Runner 不存在，请重新选择")
            if self.runner_store.has_inflight_task(project.id):
                return {
                    "dispatched": True,
                    "runner_id": project.runner_id,
                    "message": "已有待执行巡查任务在队列中，等待 Runner 拉取",
                }
            patrol_config = project.plan.patrol_config.model_copy(deep=True)
            patrol_config.patrol_name = project.name
            patrol_config.defaults.cooldown_minutes = project.notification.cooldown_minutes
            effective_dry_run = self.dry_run if dry_run is None else dry_run
            task = self.runner_store.enqueue_task(
                project_id=project.id,
                runner_id=project.runner_id,
                patrol_config=patrol_config,
                dry_run=effective_dry_run,
                notify_on_ok=notify_on_ok,
            )
            return {
                "dispatched": True,
                "task_id": task.id,
                "runner_id": project.runner_id,
                "runner_name": target_runner.name,
            }

        if project.id in self.running_projects:
            raise HTTPException(status_code=409, detail="该项目正在巡查中，请稍候")

        self.running_projects.add(project.id)
        try:
            patrol_config = project.plan.patrol_config.model_copy(deep=True)
            patrol_config.patrol_name = project.name
            patrol_config.defaults.cooldown_minutes = project.notification.cooldown_minutes
            effective_dry_run = self.dry_run if dry_run is None else dry_run
            knowledge_context = self.resolve_knowledge_context(project.knowledge_mounts)
            sandbox_request = ProjectSandboxRequest(
                project_id=project.id,
                project_name=project.name,
                goal=project.goal,
                runtime_engine=project.runtime_engine,
                patrol_config=patrol_config.model_dump(mode="json"),
                output_spec=project.plan.output_spec.model_dump(mode="json"),
                knowledge_context=knowledge_context,
                knowledge_mounts=list(project.knowledge_mounts),
                plugin_mounts=list(project.plugin_mounts),
                dry_run=effective_dry_run,
            )

            async def _sandbox_job(slot: str) -> dict[str, Any]:
                report = await self.sandbox_executor.execute(sandbox_request, slot=slot)
                return await self._finalize_project_report(
                    project,
                    patrol_config,
                    report,
                    dry_run=effective_dry_run,
                    notify_on_ok=notify_on_ok,
                )

            future = self.sandbox_scheduler.enqueue(project.id, _sandbox_job)
            result = await future
            return result
        except HTTPException:
            raise
        except Exception as exc:
            self.project_store.record_execution(
                project.id,
                interval_minutes=project.plan.interval_minutes,
                error=str(exc),
            )
            raise
        finally:
            self.running_projects.discard(project.id)

    async def _finalize_project_report(
        self,
        project: ProjectRecord,
        patrol_config: PatrolConfig,
        report: Any,
        *,
        dry_run: bool,
        notify_on_ok: bool,
    ) -> dict[str, Any]:
        """把沙箱产出的 PatrolReport 写入 Run 历史、执行冷却过滤与通知分发。"""

        class _PrecomputedAnalyzer(BaseAnalyzer):
            name = "sandbox-report"

            async def analyze(
                self,
                patrol_name: str,
                observations: list[Observation],
                *,
                extra_context: str = "",
                knowledge_store: KnowledgeStore | None = None,
                knowledge_mounts: list[str] | None = None,
                plugin_store: object | None = None,
                plugin_mounts: list[int] | None = None,
            ) -> Any:
                return report

        notifiers = _build_notifiers_from_config(project.notification, self.settings)
        project_runner = PatrolRunner(
            collectors=DEFAULT_COLLECTORS,
            analyzer=_PrecomputedAnalyzer(),
            state_store=self.state_store,
            notifiers=notifiers,
        )
        outcome = await project_runner.process_observations(
            patrol_config,
            [],
            dry_run=dry_run,
            notify_on_ok=notify_on_ok,
            project_id=project.id,
        )
        self.project_store.record_execution(
            project.id,
            interval_minutes=project.plan.interval_minutes if project.plan else 15,
            severity=outcome.report.overall_severity.value,
            error="; ".join(outcome.notification_errors) if outcome.notification_errors else None,
        )
        latest = self.state_store.get_latest_run(project_id=project.id)
        return {
            "dispatched": False,
            "run": latest,
            "notified_count": len(outcome.notified_findings),
            "suppressed_count": outcome.suppressed_count,
            "notification_errors": outcome.notification_errors,
            "runtime_engine": project.runtime_engine,
        }

    async def ingest_runner_report(
        self,
        *,
        task_id: int,
        runner_record: RunnerRecord,
        observations: list[Observation],
        error: str | None = None,
    ) -> dict[str, Any]:
        task = self.runner_store.get_task(task_id)
        if task is None or task.runner_id != runner_record.id:
            raise HTTPException(status_code=404, detail="任务不存在或不属于当前 Runner")

        project = self.project_store.get(task.project_id)
        if project is None or project.plan is None:
            self.runner_store.complete_task(task_id, status=RunnerTaskStatus.FAILED, error="项目已删除")
            raise HTTPException(status_code=404, detail="关联项目不存在")

        if error:
            self.runner_store.complete_task(task_id, status=RunnerTaskStatus.FAILED, error=error)
            self.project_store.record_execution(
                project.id,
                interval_minutes=project.plan.interval_minutes,
                error=f"Runner({runner_record.name}) 采集失败: {error}",
            )
            return {"ok": True, "status": "failed"}

        notifiers = _build_notifiers_from_config(project.notification, self.settings)
        project_runner = PatrolRunner(
            collectors=DEFAULT_COLLECTORS,
            analyzer=self.analyzer,
            state_store=self.state_store,
            notifiers=notifiers,
        )
        knowledge_context = self.resolve_knowledge_context(project.knowledge_mounts)
        outcome = await project_runner.process_observations(
            task.patrol_config,
            observations,
            dry_run=task.dry_run,
            notify_on_ok=task.notify_on_ok,
            project_id=project.id,
            extra_context=knowledge_context,
            knowledge_store=self.knowledge_store,
            knowledge_mounts=list(project.knowledge_mounts),
            plugin_store=self.plugin_store,
            plugin_mounts=list(project.plugin_mounts),
        )
        self.runner_store.complete_task(task_id, status=RunnerTaskStatus.COMPLETED)
        self.project_store.record_execution(
            project.id,
            interval_minutes=project.plan.interval_minutes,
            severity=outcome.report.overall_severity.value,
            error="; ".join(outcome.notification_errors) if outcome.notification_errors else None,
        )
        return {
            "ok": True,
            "status": "completed",
            "overall_severity": outcome.report.overall_severity.value,
            "findings_count": len(outcome.report.findings),
        }


def create_app(
    *,
    config_path: Path,
    interval_minutes: float = 15.0,
    dry_run: bool = False,
    mock_ai: bool = False,
    notify_on_ok: bool = False,
    enable_scheduler: bool = True,
    settings: AppSettings | None = None,
) -> FastAPI:
    app_settings = settings or AppSettings()
    model_config_store = ModelConfigStore(app_settings.state_db_path)

    def effective_settings() -> AppSettings:
        return model_config_store.apply_to_settings(app_settings)

    analyzer = _DynamicAnalyzer(effective_settings, mock_ai=mock_ai)
    state_store = StateStore(app_settings.state_db_path)
    auth_service = AuthService(
        app_settings.state_db_path,
        admin_username=app_settings.admin_username,
        admin_password=app_settings.admin_password,
        session_ttl_hours=app_settings.session_ttl_hours,
        totp_issuer=app_settings.totp_issuer,
    )
    project_store = ProjectStore(app_settings.state_db_path)
    session_store = SessionStore(
        app_settings.state_db_path, data_root=app_settings.state_db_path.parent
    )
    runner_store = RunnerStore(app_settings.state_db_path)
    plugin_store = PluginStore(
        app_settings.state_db_path,
        master_secret=app_settings.internal_api_token or app_settings.admin_password,
    )
    knowledge_store = KnowledgeStore(app_settings.state_db_path.parent / "knowledge")
    planner = ProjectPlanner(
        app_settings,
        mock_ai=mock_ai,
        settings_provider=effective_settings,
        knowledge_store=knowledge_store,
        plugin_store=plugin_store,
    )
    notifiers = _build_notifiers(app_settings)
    knowledge_extractor = KnowledgeExtractor(
        app_settings,
        mock_ai=mock_ai,
        settings_provider=effective_settings,
    )
    sandbox_executor = ProjectSandboxExecutor(
        app_settings,
        mock_ai=mock_ai,
        data_root=app_settings.state_db_path.parent,
    )
    sandbox_scheduler = ProjectSandboxScheduler(
        sandbox_executor, max_concurrency=app_settings.sandbox_max_concurrent
    )
    runner = PatrolRunner(
        collectors=DEFAULT_COLLECTORS,
        analyzer=analyzer,
        state_store=state_store,
        notifiers=notifiers,
    )
    runtime = ServerRuntime(
        config_path=config_path,
        interval_minutes=interval_minutes,
        dry_run=dry_run,
        mock_ai=mock_ai,
        notify_on_ok=notify_on_ok,
        settings=app_settings,
        analyzer=analyzer,
        state_store=state_store,
        auth_service=auth_service,
        project_store=project_store,
        session_store=session_store,
        runner_store=runner_store,
        plugin_store=plugin_store,
        model_config_store=model_config_store,
        sandbox_executor=sandbox_executor,
        sandbox_scheduler=sandbox_scheduler,
        knowledge_store=knowledge_store,
        knowledge_extractor=knowledge_extractor,
        planner=planner,
        runner=runner,
        lock=asyncio.Lock(),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        stop_event = asyncio.Event()
        scheduler_task: asyncio.Task[None] | None = None

        async def _multi_project_loop() -> None:
            while not stop_event.is_set():
                try:
                    due_projects = runtime.project_store.list_due_active_projects()
                    for proj in due_projects:
                        if stop_event.is_set():
                            break
                        try:
                            await runtime.execute_project_patrol(proj)
                        except Exception as exc:
                            runtime.last_error = f"Project #{proj.id}: {exc}"
                except Exception as exc:
                    runtime.last_error = str(exc)

                runtime.next_run_at = datetime.now(UTC) + timedelta(seconds=15)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=15)
                except TimeoutError:
                    continue

        runtime.sandbox_scheduler.start()

        if enable_scheduler:
            scheduler_task = asyncio.create_task(_multi_project_loop())
        try:
            yield
        finally:
            stop_event.set()
            if scheduler_task is not None:
                scheduler_task.cancel()
                try:
                    await scheduler_task
                except asyncio.CancelledError:
                    pass
            await runtime.sandbox_scheduler.stop()

    allowed_origins = [
        origin.strip()
        for origin in app_settings.allowed_origins.split(",")
        if origin.strip()
    ]
    internal_token = app_settings.internal_api_token.strip()

    app = FastAPI(
        title="inno-scout",
        version="0.2.0",
        lifespan=lifespan,
        docs_url=None if internal_token else "/docs",
        redoc_url=None,
        openapi_url=None if internal_token else "/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def verify_internal_token(request: Request, call_next):
        if internal_token and request.url.path != "/healthz":
            # 守候模式外部调用入口：允许 Bearer isk_ 密钥或已登录会话直达，
            # 具体鉴权由对应 /api/projects/{id}/invoke 与 /sessions 端点负责。
            is_standby_invoke = (
                request.method == "POST"
                and re.fullmatch(r"/api/projects/\d+/invoke", request.url.path) is not None
            )
            is_standby_sessions = (
                re.fullmatch(
                    r"/api/projects/\d+/sessions"
                    r"(?:/[^/]+(?:/(?:messages|artifacts/[^/]+))?)?",
                    request.url.path,
                )
                is not None
            )
            auth_header = request.headers.get("authorization", "").strip()
            has_standby_bearer = auth_header.lower().startswith("bearer isk_")
            has_session_header = bool(request.headers.get("x-session-token", "").strip())
            if not (
                (is_standby_invoke or is_standby_sessions)
                and (has_standby_bearer or has_session_header)
            ):
                provided = request.headers.get("x-internal-token", "")
                if not provided or not hmac.compare_digest(provided, internal_token):
                    return JSONResponse(
                        status_code=403,
                        content={
                            "detail": "Forbidden: direct access to backend API is not allowed"
                        },
                    )
        return await call_next(request)

    app.state.runtime = runtime

    def require_user(request: Request) -> UserInfo:
        session_token = request.headers.get("x-session-token", "")
        user = runtime.auth_service.get_user_by_session(session_token)
        if user is None:
            raise HTTPException(status_code=401, detail="请先登录")
        return user

    def require_admin(user: UserInfo = Depends(require_user)) -> UserInfo:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="仅管理员可执行此操作")
        return user

    @app.get("/")
    async def index() -> dict[str, str]:
        return {
            "service": "inno-scout-api",
            "version": "0.2.0",
            "healthz": "/healthz",
        }

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # === Auth & 2FA Endpoints ===

    @app.post("/api/auth/login")
    async def api_login(req: LoginRequest) -> dict[str, Any]:
        try:
            return runtime.auth_service.login_step1(req.username, req.password)
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/verify-2fa")
    async def api_verify_2fa(req: Verify2FARequest) -> dict[str, Any]:
        try:
            return runtime.auth_service.verify_2fa(req.challenge_token, req.code)
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/logout")
    async def api_logout(request: Request) -> dict[str, bool]:
        session_token = request.headers.get("x-session-token", "")
        runtime.auth_service.logout(session_token)
        return {"ok": True}

    @app.get("/api/auth/me")
    async def api_me(user: UserInfo = Depends(require_user)) -> dict[str, Any]:
        return {"user": user.to_public_dict()}

    # === Admin User Management Endpoints ===

    @app.get("/api/users")
    async def api_list_users(_: UserInfo = Depends(require_admin)) -> dict[str, Any]:
        return {"users": runtime.auth_service.list_users()}

    @app.post("/api/users")
    async def api_create_user(
        req: CreateUserRequest,
        _: UserInfo = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            created = runtime.auth_service.create_user(
                username=req.username,
                password=req.password,
                role=req.role,
                display_name=req.display_name,
            )
            return {"user": created}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.put("/api/users/{user_id}")
    async def api_update_user(
        user_id: int,
        req: UpdateUserRequest,
        admin: UserInfo = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            updated = runtime.auth_service.update_user(
                user_id,
                acting_user_id=admin.id,
                display_name=req.display_name,
                role=req.role,
                is_active=req.is_active,
            )
            return {"user": updated}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/users/{user_id}/reset-password")
    async def api_reset_user_password(
        user_id: int,
        req: ResetPasswordRequest,
        _: UserInfo = Depends(require_admin),
    ) -> dict[str, bool]:
        try:
            runtime.auth_service.reset_password(user_id, req.new_password)
            return {"ok": True}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/users/{user_id}/reset-2fa")
    async def api_reset_user_2fa(
        user_id: int,
        _: UserInfo = Depends(require_admin),
    ) -> dict[str, bool]:
        try:
            runtime.auth_service.reset_user_2fa(user_id)
            return {"ok": True}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.delete("/api/users/{user_id}")
    async def api_delete_user(
        user_id: int,
        admin: UserInfo = Depends(require_admin),
    ) -> dict[str, bool]:
        try:
            runtime.auth_service.delete_user(user_id, acting_user_id=admin.id)
            return {"deleted": True}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/2fa/setup")
    async def api_2fa_setup(user: UserInfo = Depends(require_user)) -> dict[str, str]:
        try:
            return runtime.auth_service.begin_2fa_setup(user.id)
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/2fa/enable")
    async def api_2fa_enable(
        req: Enable2FARequest,
        user: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            recovery_codes = runtime.auth_service.enable_2fa(user.id, req.code)
            return {"totp_enabled": True, "recovery_codes": recovery_codes}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/2fa/disable")
    async def api_2fa_disable(
        req: Disable2FARequest,
        user: UserInfo = Depends(require_user),
    ) -> dict[str, bool]:
        try:
            runtime.auth_service.disable_2fa(user.id, req.password, req.code)
            return {"totp_enabled": False}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # === Engines & Sandbox Queue Endpoints ===

    @app.get("/api/settings/model")
    async def api_get_model_config(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        return model_config_store.to_public(
            model_config_store.resolve(app_settings)
        ).model_dump(mode="json")

    @app.put("/api/settings/model")
    async def api_update_model_config(
        req: ModelConfigUpdate,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        return model_config_store.save(req, app_settings).model_dump(mode="json")

    @app.post("/api/settings/model/test")
    async def api_test_model_config(
        req: ModelTestRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        cfg = model_config_store.resolve(app_settings)
        return await _probe_model_endpoint(req, cfg)

    @app.get("/api/engines")
    async def api_engines(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        current = effective_settings()
        builtin_detail = (
            "本地规则分析器（MOCK_AI=true 或未配置 LLM_API_KEY）"
            if runtime.mock_ai or not current.llm_api_key.strip()
            else f"PydanticAI 巡查分析器（{current.llm_model}）"
        )
        engines: list[dict[str, Any]] = [
            {
                "kind": "builtin",
                "label": "内置巡查分析器",
                "available": True,
                "version": "",
                "binary": "",
                "detail": builtin_detail,
                "default": True,
            }
        ]
        for kind in CLI_ENGINE_KINDS:
            probe = probe_engine(kind).model_dump(mode="json")
            probe["label"] = "Codex CLI 引擎" if kind == "codex" else "Claude Code CLI 引擎"
            probe["default"] = False
            engines.append(probe)
        return {"engines": engines}

    @app.get("/api/sandbox/queue")
    async def api_sandbox_queue(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        """沙箱队列状态：并发上限 X、正在执行的槽位、排队中的任务。"""
        return runtime.sandbox_scheduler.snapshot()

    # === Project-Centric Auto-Loop Endpoints ===

    def _serialize_project(p: ProjectRecord) -> dict[str, Any]:
        data = p.model_dump(mode="json")
        data["is_running"] = p.id in runtime.running_projects
        data["services_count"] = len(p.plan.patrol_config.services) if p.plan else 0
        return data

    @app.get("/api/projects")
    async def api_list_projects(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        projects = runtime.project_store.list_all()
        return {
            "projects": [_serialize_project(p) for p in projects],
            "analyzer_name": runtime.analyzer.name,
            "mock_ai": runtime.mock_ai,
        }

    def _validate_runtime_engine(engine: str) -> str:
        clean = (engine or "builtin").strip() or "builtin"
        if clean not in VALID_RUNTIME_ENGINES:
            raise HTTPException(status_code=400, detail=f"未知的执行引擎: {engine}")
        return clean

    @app.post("/api/projects")
    async def api_create_project(
        req: CreateProjectRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        engine = _validate_runtime_engine(req.runtime_engine)
        created = runtime.project_store.create(
            name=req.name,
            role=req.role,
            goal=req.goal,
            knowledge_mounts=req.knowledge_mounts,
            plugin_mounts=req.plugin_mounts,
            runtime_engine=engine,
            execution_mode=req.execution_mode,
        )
        response: dict[str, Any] = {}
        if created.execution_mode == "standby":
            created, plaintext_key = runtime.project_store.rotate_standby_key(created.id)
            response["standby_api_key"] = plaintext_key
            response["invoke_path"] = f"/api/projects/{created.id}/invoke"
        response["project"] = _serialize_project(created)
        return response

    @app.put("/api/projects/{project_id}")
    async def api_update_project(
        project_id: int,
        req: UpdateProjectRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if req.name is not None and not req.name.strip():
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        engine = (
            _validate_runtime_engine(req.runtime_engine)
            if req.runtime_engine is not None
            else None
        )
        updated = runtime.project_store.update_project(
            project_id,
            name=req.name,
            goal=req.goal,
            knowledge_mounts=req.knowledge_mounts,
            plugin_mounts=req.plugin_mounts,
            runtime_engine=engine,
            execution_mode=req.execution_mode,
        )
        assert updated is not None
        response: dict[str, Any] = {}
        if updated.execution_mode == "standby" and not updated.standby_api_key_prefix:
            updated, plaintext_key = runtime.project_store.rotate_standby_key(project_id)
            response["standby_api_key"] = plaintext_key
            response["invoke_path"] = f"/api/projects/{project_id}/invoke"
        response["project"] = _serialize_project(updated)
        return response

    @app.post("/api/projects/{project_id}/standby-key/rotate")
    async def api_project_rotate_standby_key(
        project_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        updated, plaintext_key = runtime.project_store.rotate_standby_key(project_id)
        return {
            "project": _serialize_project(updated),
            "standby_api_key": plaintext_key,
            "invoke_path": f"/api/projects/{project_id}/invoke",
        }

    def _authorize_standby(request: Request, project_id: int) -> ProjectRecord:
        """守候模式端点鉴权：Bearer isk_ 密钥或已登录控制台会话二选一。"""
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if project.execution_mode != "standby":
            raise HTTPException(
                status_code=400, detail="该项目当前处于巡查模式，请先切换为守候模式"
            )
        auth_header = request.headers.get("authorization", "").strip()
        if auth_header:
            scheme, _, token = auth_header.partition(" ")
            if (
                scheme.lower() == "bearer"
                and token.strip()
                and runtime.project_store.verify_standby_key(project_id, token.strip()) is not None
            ):
                return project
            raise HTTPException(status_code=401, detail="守候调用密钥无效或已轮换")
        session_token = request.headers.get("x-session-token", "")
        if runtime.auth_service.get_user_by_session(session_token) is not None:
            return project
        raise HTTPException(status_code=401, detail="缺少有效的守候调用密钥")

    async def _parse_session_request(request: Request) -> dict[str, Any]:
        """解析守候会话请求：支持 application/json 与 multipart/form-data。"""
        content_type = request.headers.get("content-type", "")
        input_text = ""
        payload: dict[str, Any] = {}
        context = ""
        files: list[tuple[str, bytes, str]] = []
        async_mode = False
        callback_url = ""

        def _parse_payload_raw(raw: Any) -> dict[str, Any]:
            if raw is None or raw == "":
                return {}
            if isinstance(raw, dict):
                return raw
            try:
                parsed = json.loads(str(raw))
            except (ValueError, TypeError):
                return {"payload": str(raw)}
            return parsed if isinstance(parsed, dict) else {"payload": parsed}

        if content_type.lower().startswith("multipart/form-data"):
            form = await request.form()
            input_text = str(form.get("input") or "")
            payload = _parse_payload_raw(form.get("payload"))
            context = str(form.get("context") or "")
            async_mode = str(form.get("async_mode") or "").strip().lower() in {
                "true",
                "1",
                "yes",
            }
            callback_url = str(form.get("callback_url") or "").strip()
            for key in ("files", "file"):
                for item in form.getlist(key):
                    if isinstance(item, str):
                        continue
                    raw_name = str(getattr(item, "filename", "") or "")
                    if not raw_name:
                        continue
                    raw_bytes = await item.read()
                    item_type = str(getattr(item, "content_type", "") or "")
                    files.append((raw_name, raw_bytes, item_type))
        else:
            try:
                body = await request.json()
            except Exception:  # noqa: BLE001 - 空请求体 / 非 JSON 视为空输入
                body = {}
            if not isinstance(body, dict):
                body = {}
            input_text = str(body.get("input") or "")
            payload = _parse_payload_raw(body.get("payload"))
            context = str(body.get("context") or "")
            async_mode = bool(body.get("async_mode", False))
            callback_url = str(body.get("callback_url") or "").strip()
            for item in body.get("files") or []:
                if not isinstance(item, dict):
                    continue
                filename = str(item.get("filename") or "")
                if not filename:
                    continue
                raw_bytes = _decode_base64_content(str(item.get("content_base64") or ""))
                files.append((filename, raw_bytes, str(item.get("content_type") or "")))

        parts: list[str] = []
        if input_text.strip():
            parts.append(input_text.strip())
        if payload:
            parts.append(
                "PAYLOAD (JSON):\n" + json.dumps(payload, ensure_ascii=False, indent=2)
            )
        if context.strip():
            parts.append("CONTEXT:\n" + context.strip())
        return {
            "input_text": "\n\n".join(parts),
            "files": files,
            "async_mode": async_mode,
            "callback_url": callback_url,
        }

    def _session_turn_payload(project_id: int, completed: SessionRecord) -> dict[str, Any]:
        return {
            "ok": True,
            "project_id": project_id,
            "session_id": completed.session_id,
            "status": completed.status,
            "engine_used": completed.engine_used,
            "summary": completed.summary,
            "output": completed.output_text,
            "text": completed.output_text,
            "artifacts": [a.model_dump(mode="json") for a in completed.artifacts],
            "mounted_knowledge": completed.mounted_knowledge,
            "mounted_plugins": completed.mounted_plugins,
            "duration_ms": completed.duration_ms,
            "session": completed.model_dump(mode="json"),
        }

    async def _fire_callback(callback_url: str, payload: dict[str, Any]) -> None:
        if not callback_url:
            return
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(callback_url, json=payload)
        except Exception:  # noqa: BLE001 - 回调失败不影响主流程
            pass

    def _session_job(
        project: ProjectRecord,
        session: SessionRecord,
        callback_url: str,
    ) -> Any:
        async def _job(slot: str) -> SessionRecord:
            try:
                completed = await execute_session_turn(
                    runtime.settings,
                    project,
                    session,
                    runtime.session_store,
                    knowledge_store=runtime.knowledge_store,
                    plugin_store=runtime.plugin_store,
                    mock_ai=runtime.mock_ai,
                )
            except Exception as exc:  # noqa: BLE001
                runtime.project_store.record_standby_invocation(
                    project.id, error=str(exc)[:1000]
                )
                await _fire_callback(
                    callback_url,
                    {
                        "ok": False,
                        "project_id": project.id,
                        "session_id": session.session_id,
                        "status": "failed",
                        "error": str(exc)[:500],
                    },
                )
                raise
            runtime.project_store.record_standby_invocation(project.id)
            await _fire_callback(callback_url, _session_turn_payload(project.id, completed))
            return completed

        return _job

    async def _run_session_turn_endpoint(
        project: ProjectRecord,
        session: SessionRecord,
        *,
        async_mode: bool,
        callback_url: str,
        accepted_status: int = 200,
    ) -> Any:
        job = _session_job(project, session, callback_url)
        if async_mode:
            future = runtime.sandbox_scheduler.enqueue(project.id, job)

            def _consume(fut: Any) -> None:
                if not fut.cancelled():
                    try:
                        fut.exception()
                    except Exception:  # noqa: BLE001
                        pass

            future.add_done_callback(_consume)
            return JSONResponse(
                status_code=accepted_status,
                content={
                    "ok": True,
                    "project_id": project.id,
                    "session_id": session.session_id,
                    "status": "queued",
                    "poll_url": (
                        f"/api/projects/{project.id}/sessions/{session.session_id}"
                    ),
                    "session": session.model_dump(mode="json"),
                },
            )
        try:
            future = runtime.sandbox_scheduler.enqueue(project.id, job)
            completed = await future
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=500, detail=f"守候调用失败: {str(exc)[:500]}"
            ) from exc
        return _session_turn_payload(project.id, completed)

    @app.post("/api/projects/{project_id}/invoke")
    @app.post("/api/projects/{project_id}/sessions")
    async def api_project_invoke(project_id: int, request: Request) -> Any:
        """守候模式会话入口：支持 Bearer isk_ 密钥或已登录控制台会话（UI 测试调用）。"""
        project = _authorize_standby(request, project_id)
        parsed = await _parse_session_request(request)
        try:
            session = runtime.session_store.create_session(
                project.id,
                parsed["input_text"],
                parsed["files"],
                engine_used=project.runtime_engine,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return await _run_session_turn_endpoint(
            project,
            session,
            async_mode=parsed["async_mode"],
            callback_url=parsed["callback_url"],
            accepted_status=202,
        )

    @app.get("/api/projects/{project_id}/sessions")
    async def api_list_project_sessions(
        project_id: int,
        request: Request,
    ) -> dict[str, Any]:
        _authorize_standby(request, project_id)
        sessions = runtime.session_store.list_sessions(project_id)
        return {"sessions": [s.model_dump(mode="json") for s in sessions]}

    @app.get("/api/projects/{project_id}/sessions/{session_id}")
    async def api_get_project_session(
        project_id: int,
        session_id: str,
        request: Request,
    ) -> dict[str, Any]:
        _authorize_standby(request, project_id)
        session = runtime.session_store.get_session(project_id, session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        return {"session": session.model_dump(mode="json")}

    @app.post("/api/projects/{project_id}/sessions/{session_id}/messages")
    async def api_append_project_session_message(
        project_id: int,
        session_id: str,
        request: Request,
    ) -> Any:
        project = _authorize_standby(request, project_id)
        existing = runtime.session_store.get_session(project_id, session_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        parsed = await _parse_session_request(request)
        try:
            session = runtime.session_store.append_user_turn(
                session_id,
                parsed["input_text"],
                parsed["files"],
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return await _run_session_turn_endpoint(
            project,
            session,
            async_mode=parsed["async_mode"],
            callback_url=parsed["callback_url"],
            accepted_status=202,
        )

    @app.get("/api/projects/{project_id}/sessions/{session_id}/artifacts/{filename}")
    async def api_get_project_session_artifact(
        project_id: int,
        session_id: str,
        filename: str,
        request: Request,
    ) -> FileResponse:
        _authorize_standby(request, project_id)
        try:
            path = runtime.session_store.resolve_artifact_path(
                project_id, session_id, filename
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="附件不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return FileResponse(path, media_type=media_type, filename=path.name)

    @app.get("/api/projects/{project_id}")
    async def api_get_project(
        project_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"project": _serialize_project(project)}

    @app.delete("/api/projects/{project_id}")
    async def api_delete_project(
        project_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, bool]:
        deleted = runtime.project_store.delete(project_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"deleted": True}

    @app.post("/api/projects/{project_id}/intake")
    async def api_project_intake(
        project_id: int,
        req: IntakeGenerateRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        goal = req.goal.strip()
        if not goal:
            raise HTTPException(status_code=400, detail="请先描述该项目要做什么")
        knowledge_context = runtime.resolve_knowledge_context(project.knowledge_mounts)
        intake_kwargs: dict[str, Any] = {
            "knowledge_context": knowledge_context,
            "knowledge_store": runtime.knowledge_store,
            "knowledge_mounts": list(project.knowledge_mounts),
        }
        if project.plugin_mounts:
            intake_kwargs["plugin_store"] = runtime.plugin_store
            intake_kwargs["plugin_mounts"] = list(project.plugin_mounts)
        questions = await runtime.planner.generate_intake_questions(
            project,
            goal,
            **intake_kwargs,
        )
        updated = runtime.project_store.save_intake_questions(
            project_id,
            goal=goal,
            questions=questions,
        )
        assert updated is not None
        return {"project": _serialize_project(updated)}

    @app.post("/api/projects/{project_id}/plan")
    async def api_project_generate_plan(
        project_id: int,
        req: PlanGenerateRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        knowledge_context = runtime.resolve_knowledge_context(project.knowledge_mounts)
        plan_kwargs: dict[str, Any] = {
            "knowledge_context": knowledge_context,
            "knowledge_store": runtime.knowledge_store,
            "knowledge_mounts": list(project.knowledge_mounts),
        }
        if project.plugin_mounts:
            plan_kwargs["plugin_store"] = runtime.plugin_store
            plan_kwargs["plugin_mounts"] = list(project.plugin_mounts)
        plan = await runtime.planner.generate_plan(
            project,
            req.answers,
            **plan_kwargs,
        )
        updated = runtime.project_store.save_plan(
            project_id,
            answers=req.answers,
            plan=plan,
            keep_status=False,
        )
        assert updated is not None
        return {"project": _serialize_project(updated)}

    @app.put("/api/projects/{project_id}/plan")
    async def api_project_update_plan(
        project_id: int,
        req: PlanUpdateRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if req.update_runner and req.runner_id is not None:
            if runtime.runner_store.get_runner(req.runner_id) is None:
                raise HTTPException(status_code=400, detail="指定的 Target Runner 不存在")
        updated = runtime.project_store.save_plan(
            project_id,
            answers=None,
            plan=req.plan,
            notification=req.notification,
            knowledge_mounts=req.knowledge_mounts,
            runner_id=req.runner_id,
            update_runner=req.update_runner,
            keep_status=project.status in (ProjectStatus.ACTIVE, ProjectStatus.PAUSED),
        )
        assert updated is not None
        return {"project": _serialize_project(updated)}

    @app.post("/api/projects/{project_id}/activate")
    async def api_project_activate(
        project_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if project.plan is None:
            raise HTTPException(status_code=400, detail="请先完成 AI 行程定制再启动")
        updated = runtime.project_store.set_status(
            project_id,
            ProjectStatus.ACTIVE,
            schedule_immediately=True,
        )
        assert updated is not None
        # 启动时立即执行首轮，让管理员马上看到监控结果
        outcome = await runtime.execute_project_patrol(updated, dry_run=False)
        refreshed = runtime.project_store.get(project_id)
        assert refreshed is not None
        return {"project": _serialize_project(refreshed), "first_run": outcome}

    @app.post("/api/projects/{project_id}/pause")
    async def api_project_pause(
        project_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        updated = runtime.project_store.set_status(project_id, ProjectStatus.PAUSED)
        if updated is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"project": _serialize_project(updated)}

    @app.post("/api/projects/{project_id}/run")
    async def api_project_run_now(
        project_id: int,
        req: TriggerPatrolRequest | None = None,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        project = runtime.project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        body = req or TriggerPatrolRequest()
        result = await runtime.execute_project_patrol(
            project,
            dry_run=body.dry_run,
            notify_on_ok=body.notify_on_ok,
        )
        refreshed = runtime.project_store.get(project_id)
        return {
            **result,
            "project": _serialize_project(refreshed) if refreshed else None,
        }

    @app.get("/api/projects/{project_id}/runs")
    async def api_project_runs(
        project_id: int,
        limit: int = 20,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 100))
        return {"runs": runtime.state_store.list_runs(limit=safe_limit, project_id=project_id)}

    @app.get("/api/projects/{project_id}/runs/latest")
    async def api_project_latest_run(
        project_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        return {"run": runtime.state_store.get_latest_run(project_id=project_id)}

    # === Target Runner Management (Admin) ===

    @app.get("/api/runners")
    async def api_list_runners(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        runners = runtime.runner_store.list_runners()
        return {"runners": [r.to_public_dict() for r in runners]}

    @app.post("/api/runners")
    async def api_create_runner(
        req: CreateRunnerRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="Runner 名称不能为空")
        created, raw_token = runtime.runner_store.create_runner(
            name=req.name,
            description=req.description,
        )
        return {"runner": created.to_public_dict(), "token": raw_token}

    @app.delete("/api/runners/{runner_id}")
    async def api_delete_runner(
        runner_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, bool]:
        deleted = runtime.runner_store.delete_runner(runner_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Runner 不存在")
        return {"deleted": True}

    # === Target Runner Agent Endpoints (Bearer runner_token auth) ===

    def require_runner(request: Request) -> RunnerRecord:
        auth_header = request.headers.get("authorization", "")
        token = ""
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
        runner_rec = runtime.runner_store.authenticate_runner(token)
        if runner_rec is None:
            raise HTTPException(status_code=401, detail="无效的 Runner Token")
        return runner_rec

    @app.post("/api/runner-agent/heartbeat")
    async def api_runner_heartbeat(
        req: RunnerHeartbeatRequest,
        runner_rec: RunnerRecord = Depends(require_runner),
    ) -> dict[str, Any]:
        updated = runtime.runner_store.record_heartbeat(
            runner_rec.id,
            hostname=req.hostname,
            version=req.version,
            capabilities=req.capabilities,
        )
        return {"ok": True, "runner": updated.to_public_dict() if updated else None}

    @app.post("/api/runner-agent/poll")
    async def api_runner_poll(
        runner_rec: RunnerRecord = Depends(require_runner),
    ) -> dict[str, Any]:
        tasks = runtime.runner_store.claim_pending_tasks(runner_rec.id, limit=5)
        return {"tasks": [t.model_dump(mode="json") for t in tasks]}

    @app.post("/api/runner-agent/tasks/{task_id}/report")
    async def api_runner_report(
        task_id: int,
        req: RunnerReportRequest,
        runner_rec: RunnerRecord = Depends(require_runner),
    ) -> dict[str, Any]:
        return await runtime.ingest_runner_report(
            task_id=task_id,
            runner_record=runner_rec,
            observations=req.observations,
            error=req.error,
        )

    # === Plugin Management Endpoints ===

    @app.get("/api/plugins")
    async def api_list_plugins(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        plugins = runtime.plugin_store.list_plugins()
        env_status = probe_runtime_env()
        return {
            "plugins": [p.model_dump(mode="json") for p in plugins],
            "runtime_env": env_status.model_dump(mode="json"),
        }

    @app.post("/api/plugins")
    async def api_create_plugin(
        req: CreatePluginRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="插件名称不能为空")
        created = runtime.plugin_store.create_plugin(
            name=req.name,
            slug=req.slug,
            description=req.description,
            runtime=req.runtime,
            plugin_md=req.plugin_md,
            script_code=req.script_code,
            timeout_seconds=req.timeout_seconds,
        )
        return {"plugin": created.model_dump(mode="json")}

    @app.get("/api/plugins/chat/engines")
    async def api_plugin_chat_engines(
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        cfg = model_config_store.resolve(app_settings)
        engines = list_configured_chat_engines(
            effective_settings(),
            cfg,
            mock_ai=runtime.mock_ai,
        )
        return {"engines": [e.model_dump(mode="json") for e in engines]}

    @app.post("/api/plugins/chat")
    async def api_plugin_chat(
        req: PluginChatRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        cfg = model_config_store.resolve(app_settings)
        try:
            response = await chat_build_plugin(
                req,
                effective_settings(),
                cfg,
                mock_ai=runtime.mock_ai,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return response.model_dump(mode="json")

    @app.get("/api/plugins/{plugin_id}")
    async def api_get_plugin(
        plugin_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        plugin = runtime.plugin_store.get_plugin(plugin_id)
        if plugin is None:
            raise HTTPException(status_code=404, detail="插件不存在")
        return {"plugin": plugin.model_dump(mode="json")}

    @app.put("/api/plugins/{plugin_id}")
    async def api_update_plugin(
        plugin_id: int,
        req: UpdatePluginRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        updated = runtime.plugin_store.update_plugin(
            plugin_id,
            name=req.name,
            description=req.description,
            runtime=req.runtime,
            enabled=req.enabled,
            plugin_md=req.plugin_md,
            script_code=req.script_code,
            timeout_seconds=req.timeout_seconds,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="插件不存在")
        return {"plugin": updated.model_dump(mode="json")}

    @app.delete("/api/plugins/{plugin_id}")
    async def api_delete_plugin(
        plugin_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, bool]:
        deleted = runtime.plugin_store.delete_plugin(plugin_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="插件不存在")
        return {"deleted": True}

    @app.post("/api/plugins/{plugin_id}/secrets")
    async def api_upsert_plugin_secret(
        plugin_id: int,
        req: UpsertPluginSecretRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        if not req.key_name.strip() or not req.value.strip():
            raise HTTPException(status_code=400, detail="Key 名称与密钥值不能为空")
        try:
            updated = runtime.plugin_store.upsert_secret(
                plugin_id,
                key_name=req.key_name,
                value=req.value,
                is_secret=req.is_secret,
                description=req.description,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="插件不存在")
        return {"plugin": updated.model_dump(mode="json")}

    @app.delete("/api/plugins/{plugin_id}/secrets/{key_name}")
    async def api_delete_plugin_secret(
        plugin_id: int,
        key_name: str,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        updated = runtime.plugin_store.delete_secret(plugin_id, key_name)
        if updated is None:
            raise HTTPException(status_code=404, detail="插件不存在")
        return {"plugin": updated.model_dump(mode="json")}

    @app.post("/api/plugins/{plugin_id}/test")
    async def api_test_plugin(
        plugin_id: int,
        req: TestPluginRequest | None = None,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        plugin = runtime.plugin_store.get_plugin(plugin_id)
        if plugin is None:
            raise HTTPException(status_code=404, detail="插件不存在")
        secrets_map = runtime.plugin_store.get_decrypted_secrets(plugin_id)
        body = req or TestPluginRequest()
        result = await execute_plugin(
            plugin,
            secrets_map=secrets_map,
            input_payload=body.input_payload,
        )
        runtime.plugin_store.record_run(plugin_id, ok=result.ok)
        refreshed = runtime.plugin_store.get_plugin(plugin_id)
        return {
            "result": result.model_dump(mode="json"),
            "plugin": refreshed.model_dump(mode="json") if refreshed else None,
        }

    # === Legacy Global Patrol Endpoints (兼容保留) ===

    @app.get("/api/status")
    async def api_status(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        cfg = runtime.load_config_safe()
        services = (
            [
                {
                    "name": s.name,
                    "owner": s.owner,
                    "base_url": s.base_url,
                    "health_enabled": s.health.enabled,
                    "security_enabled": s.security.enabled,
                }
                for s in cfg.services
            ]
            if cfg
            else []
        )
        return {
            "patrol_name": cfg.patrol_name if cfg else "unknown",
            "config_path": str(runtime.config_path),
            "interval_minutes": runtime.interval_minutes,
            "analyzer_name": runtime.analyzer.name,
            "mock_ai": runtime.mock_ai,
            "dry_run": runtime.dry_run,
            "is_running": runtime.is_running,
            "last_error": runtime.last_error,
            "next_run_at": runtime.next_run_at.isoformat() if runtime.next_run_at else None,
            "services_count": len(services),
            "services": services,
            "notifiers": [n.name for n in runtime.runner.notifiers],
        }

    @app.get("/api/runs")
    async def api_list_runs(
        limit: int = 20,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 100))
        return {"runs": runtime.state_store.list_runs(limit=safe_limit)}

    @app.get("/api/runs/latest")
    async def api_latest_run(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        return {"run": runtime.state_store.get_latest_run()}

    @app.get("/api/runs/{run_id}")
    async def api_get_run(
        run_id: int,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        run = runtime.state_store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        return {"run": run}

    @app.post("/api/patrol/run")
    async def api_trigger_patrol(
        req: TriggerPatrolRequest | None = None,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        body = req or TriggerPatrolRequest()
        return await runtime.execute_patrol(
            dry_run=body.dry_run,
            notify_on_ok=body.notify_on_ok,
        )

    # === Knowledge Management Endpoints (Obsidian 风格 Markdown 知识库) ===

    knowledge_tasks: set[asyncio.Task[Any]] = set()

    def _spawn_knowledge_task(coro: Any) -> None:
        task = asyncio.create_task(coro)
        knowledge_tasks.add(task)
        task.add_done_callback(knowledge_tasks.discard)

    async def _run_ai_analysis(note_path: str, hint: str) -> None:
        store = runtime.knowledge_store
        try:
            note = store.get_note(note_path)
            analysis, engine_used = await generate_ai_analysis_with_engine(
                note.source_filename or note.name,
                note.body or note.content,
                hint,
                settings=effective_settings(),
                mock_ai=mock_ai or runtime.knowledge_extractor.mock_ai,
                model_config=model_config_store.resolve(app_settings),
            )
            store.save_ai_analysis(
                note_path, analysis, status="ready", ai_engine=engine_used
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 后台任务失败写入 failed 状态
            try:
                store.set_ai_status(note_path, "failed", error=str(exc))
            except Exception:  # noqa: BLE001 - 笔记可能已被删除/移动
                pass

    def _schedule_ai_analysis(note_path: str, hint: str) -> None:
        runtime.knowledge_store.set_ai_status(note_path, "running")
        _spawn_knowledge_task(_run_ai_analysis(note_path, hint))

    @app.get("/api/knowledge/tree")
    async def api_knowledge_tree(_: UserInfo = Depends(require_user)) -> dict[str, Any]:
        tree = runtime.knowledge_store.list_tree()

        def _count(nodes: list[Any], kind: str) -> int:
            total = 0
            for node in nodes:
                if node.kind == kind:
                    total += 1
                total += _count(node.children, kind)
            return total

        return {
            "tree": [node.model_dump(mode="json") for node in tree],
            "total_files": _count(tree, "file"),
            "total_folders": _count(tree, "folder"),
        }

    @app.post("/api/knowledge/folders")
    async def api_knowledge_create_folder(
        req: KnowledgeFolderRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            node = runtime.knowledge_store.create_folder(req.path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"folder": node.model_dump(mode="json")}

    @app.patch("/api/knowledge/folders")
    async def api_knowledge_rename_folder(
        req: KnowledgeFolderRenameRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            node = runtime.knowledge_store.rename_folder(req.old_path, req.new_path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"folder": node.model_dump(mode="json")}

    @app.delete("/api/knowledge/folders")
    async def api_knowledge_delete_folder(
        path: str,
        recursive: bool = False,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, bool]:
        try:
            runtime.knowledge_store.delete_folder(path, recursive=recursive)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"deleted": True}

    @app.get("/api/knowledge/notes")
    async def api_knowledge_get_note(
        path: str,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            note = runtime.knowledge_store.get_note(path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.put("/api/knowledge/notes")
    async def api_knowledge_save_note(
        req: KnowledgeSaveNoteRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            note = runtime.knowledge_store.save_note(
                req.path, req.content, new_path=req.new_path
            )
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.delete("/api/knowledge/notes")
    async def api_knowledge_delete_note(
        path: str,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, bool]:
        try:
            runtime.knowledge_store.delete_note(path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"deleted": True}

    @app.post("/api/knowledge/notes/move")
    async def api_knowledge_move_note(
        req: KnowledgeMoveNoteRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            note = runtime.knowledge_store.move_note(
                req.old_path,
                target_folder=req.target_folder,
                new_name=req.new_name,
            )
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.put("/api/knowledge/ai-analysis")
    async def api_knowledge_save_ai_analysis(
        req: KnowledgeAiAnalysisRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            note = runtime.knowledge_store.save_ai_analysis(
                req.path, req.content, status="ready"
            )
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.post("/api/knowledge/extract")
    async def api_knowledge_extract(
        req: KnowledgeExtractRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            raw_bytes: bytes | None = None
            if req.content_base64.strip():
                raw_bytes = _decode_base64_content(req.content_base64)
            raw_text: str | None = req.raw_text if req.raw_text != "" else None
            if raw_bytes is None and raw_text is None:
                raise ValueError("content_base64 与 raw_text 不能同时为空")
            filename = req.filename or "material"
            if raw_bytes is not None and not is_supported_filename(filename):
                suffix = Path(filename).suffix.lower()
                raise ValueError(
                    f"不支持该文件格式 ({suffix or '未知'})，仅支持可转换为 Markdown 的文档"
                )
            slug, markdown = convert_to_original_markdown(filename, raw_bytes, raw_text)
            target_name = req.target_name.strip() or slug
            folder = req.folder.strip().strip("/")
            rel_path = f"{folder}/{target_name}" if folder else target_name
            note = runtime.knowledge_store.save_note(rel_path, markdown)
            if req.use_ai:
                _schedule_ai_analysis(note.path, req.hint)
                note = runtime.knowledge_store.get_note(note.path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.post("/api/knowledge/ai-analysis/trigger")
    async def api_knowledge_trigger_ai_analysis(
        req: KnowledgeRefineRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            note = runtime.knowledge_store.get_note(req.path)
            _schedule_ai_analysis(note.path, req.hint)
            note = runtime.knowledge_store.get_note(note.path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.post("/api/knowledge/refine")
    async def api_knowledge_refine(
        req: KnowledgeRefineRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        try:
            note = runtime.knowledge_store.get_note(req.path)
            _schedule_ai_analysis(note.path, req.hint)
            note = runtime.knowledge_store.get_note(note.path)
        except (ValueError, OSError) as exc:
            raise _knowledge_http_error(exc) from exc
        return {"note": note.model_dump(mode="json")}

    @app.post("/api/knowledge/preview-context")
    async def api_knowledge_preview_context(
        req: KnowledgePreviewContextRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        summary = runtime.knowledge_store.resolve_mounts(req.mounts)
        return summary.model_dump(mode="json")

    return app
