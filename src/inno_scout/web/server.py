from __future__ import annotations

import asyncio
import hmac
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from inno_scout.analyzer import BaseAnalyzer, MockAnalyzer, OpenAIAnalyzer
from inno_scout.auth import AuthError, AuthService, UserInfo
from inno_scout.collectors import DEFAULT_COLLECTORS
from inno_scout.config import AppSettings, PatrolConfig, load_patrol_config
from inno_scout.notifiers import BaseNotifier, FeishuNotifier, WebhookNotifier
from inno_scout.projects import (
    NotificationConfig,
    ProjectPlan,
    ProjectPlanner,
    ProjectRecord,
    ProjectStatus,
    ProjectStore,
)
from inno_scout.runner import PatrolRunner
from inno_scout.state import StateStore


class TriggerPatrolRequest(BaseModel):
    dry_run: bool | None = None
    notify_on_ok: bool = False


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


class IntakeGenerateRequest(BaseModel):
    goal: str


class PlanGenerateRequest(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)


class PlanUpdateRequest(BaseModel):
    plan: ProjectPlan
    notification: NotificationConfig | None = None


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
    if mock_ai:
        return MockAnalyzer()
    return OpenAIAnalyzer(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )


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
    planner: ProjectPlanner
    runner: PatrolRunner
    lock: asyncio.Lock
    running_projects: set[int] = field(default_factory=set)
    is_running: bool = False
    last_error: str | None = None
    next_run_at: datetime | None = None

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
        if project.id in self.running_projects:
            raise HTTPException(status_code=409, detail="该项目正在巡查中，请稍候")

        self.running_projects.add(project.id)
        try:
            patrol_config = project.plan.patrol_config.model_copy(deep=True)
            patrol_config.patrol_name = project.name
            patrol_config.defaults.cooldown_minutes = project.notification.cooldown_minutes

            notifiers = _build_notifiers_from_config(project.notification, self.settings)
            project_runner = PatrolRunner(
                collectors=DEFAULT_COLLECTORS,
                analyzer=self.analyzer,
                state_store=self.state_store,
                notifiers=notifiers,
            )
            effective_dry_run = self.dry_run if dry_run is None else dry_run
            outcome = await project_runner.run_once(
                patrol_config,
                dry_run=effective_dry_run,
                notify_on_ok=notify_on_ok,
                project_id=project.id,
            )
            self.project_store.record_execution(
                project.id,
                interval_minutes=project.plan.interval_minutes,
                severity=outcome.report.overall_severity.value,
                error="; ".join(outcome.notification_errors) if outcome.notification_errors else None,
            )
            latest = self.state_store.get_latest_run(project_id=project.id)
            return {
                "run": latest,
                "notified_count": len(outcome.notified_findings),
                "suppressed_count": outcome.suppressed_count,
                "notification_errors": outcome.notification_errors,
            }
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
    analyzer = _build_analyzer(app_settings, mock_ai=mock_ai)
    state_store = StateStore(app_settings.state_db_path)
    auth_service = AuthService(
        app_settings.state_db_path,
        admin_username=app_settings.admin_username,
        admin_password=app_settings.admin_password,
        session_ttl_hours=app_settings.session_ttl_hours,
        totp_issuer=app_settings.totp_issuer,
    )
    project_store = ProjectStore(app_settings.state_db_path)
    planner = ProjectPlanner(app_settings, mock_ai=mock_ai)
    notifiers = _build_notifiers(app_settings)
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
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def verify_internal_token(request: Request, call_next):
        if internal_token and request.url.path != "/healthz":
            provided = request.headers.get("x-internal-token", "")
            if not provided or not hmac.compare_digest(provided, internal_token):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Forbidden: direct access to backend API is not allowed"},
                )
        return await call_next(request)

    app.state.runtime = runtime

    def require_user(request: Request) -> UserInfo:
        session_token = request.headers.get("x-session-token", "")
        user = runtime.auth_service.get_user_by_session(session_token)
        if user is None:
            raise HTTPException(status_code=401, detail="请先登录")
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
        return {
            "user": {
                "username": user.username,
                "totp_enabled": user.totp_enabled,
            }
        }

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

    @app.post("/api/projects")
    async def api_create_project(
        req: CreateProjectRequest,
        _: UserInfo = Depends(require_user),
    ) -> dict[str, Any]:
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        created = runtime.project_store.create(name=req.name, role=req.role, goal=req.goal)
        return {"project": _serialize_project(created)}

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
        questions = await runtime.planner.generate_intake_questions(project, goal)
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
        plan = await runtime.planner.generate_plan(project, req.answers)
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
        updated = runtime.project_store.save_plan(
            project_id,
            answers=None,
            plan=req.plan,
            notification=req.notification,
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

    return app
