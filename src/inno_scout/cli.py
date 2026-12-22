from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from inno_scout.analyzer import BaseAnalyzer, MockAnalyzer, OpenAIAnalyzer
from inno_scout.collectors import DEFAULT_COLLECTORS
from inno_scout.config import AppSettings, load_patrol_config
from inno_scout.models import Severity
from inno_scout.notifiers import BaseNotifier, FeishuNotifier, WebhookNotifier
from inno_scout.runner import PatrolOutcome, PatrolRunner
from inno_scout.state import StateStore

app = typer.Typer(
    name="inno-scout",
    help="AI-powered automated patrol bot for internal service health and security.",
    no_args_is_help=True,
)
console = Console()

SEVERITY_STYLE = {
    Severity.OK: "green",
    Severity.INFO: "cyan",
    Severity.WARNING: "yellow",
    Severity.CRITICAL: "bold red",
}


def _build_notifiers(settings: AppSettings) -> list[BaseNotifier]:
    notifiers: list[BaseNotifier] = []
    if settings.feishu_webhook_url:
        notifiers.append(
            FeishuNotifier(
                webhook_url=settings.feishu_webhook_url,
                secret=settings.feishu_webhook_secret,
            )
        )
    if settings.generic_webhook_url:
        notifiers.append(
            WebhookNotifier(
                url=settings.generic_webhook_url,
                bearer_token=settings.generic_webhook_token,
            )
        )
    return notifiers


def _build_analyzer(settings: AppSettings, mock_ai: bool) -> BaseAnalyzer:
    if mock_ai:
        return MockAnalyzer()
    return OpenAIAnalyzer(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def _render_outcome(outcome: PatrolOutcome, dry_run: bool) -> None:
    report = outcome.report
    sev_style = SEVERITY_STYLE.get(report.overall_severity, "white")

    console.print(
        Panel(
            f"[bold]任务[/bold]: {report.patrol_name}\n"
            f"[bold]分析器[/bold]: {report.analyzer_name}\n"
            f"[bold]综合等级[/bold]: [{sev_style}]{report.overall_severity.value.upper()}[/{sev_style}]\n"
            f"[bold]摘要[/bold]: {report.executive_summary}",
            title="inno-scout Patrol Report",
            border_style=sev_style,
        )
    )

    if report.findings:
        table = Table(title="AI Findings")
        table.add_column("Severity", no_wrap=True)
        table.add_column("Category", no_wrap=True)
        table.add_column("Service", no_wrap=True)
        table.add_column("Title")
        table.add_column("Recommendation")
        for f in report.findings:
            style = SEVERITY_STYLE.get(f.severity, "white")
            table.add_row(
                f"[{style}]{f.severity.value.upper()}[/{style}]",
                f.category.value,
                f.service,
                f.title,
                f.recommendation,
            )
        console.print(table)
    else:
        console.print("[green]No findings reported.[/green]")

    mode = "DRY-RUN (未发送外部通知)" if dry_run else f"已通知 {len(outcome.notified_findings)} 项"
    console.print(
        f"[dim]观测数: {len(outcome.observations)} | 冷却抑制: {outcome.suppressed_count} | 通知状态: {mode}[/dim]"
    )
    for err in outcome.notification_errors:
        console.print(f"[red]Notification error: {err}[/red]")


@app.command()
def run(
    config: Path = typer.Option(
        Path("config/targets.example.yaml"),
        "--config",
        "-c",
        help="巡查目标 YAML 配置文件路径",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="仅执行采集与 AI 分析，不触发飞书/Webhook 通知",
    ),
    mock_ai: bool = typer.Option(
        False,
        "--mock-ai",
        help="使用本地规则 Mock 分析器（无需配置 LLM_API_KEY）",
    ),
    notify_on_ok: bool = typer.Option(
        False,
        "--notify-on-ok",
        help="即使所有检查正常也发送巡查摘要通知",
    ),
) -> None:
    """执行一次完整的服务健康与安全巡查。"""
    settings = AppSettings()
    effective_dry_run = dry_run or settings.dry_run
    effective_mock_ai = mock_ai or settings.mock_ai
    patrol_config = load_patrol_config(config)
    analyzer = _build_analyzer(settings, mock_ai=effective_mock_ai)
    state_store = StateStore(settings.state_db_path)
    notifiers = _build_notifiers(settings)

    runner = PatrolRunner(
        collectors=DEFAULT_COLLECTORS,
        analyzer=analyzer,
        state_store=state_store,
        notifiers=notifiers,
    )
    outcome = asyncio.run(
        runner.run_once(patrol_config, dry_run=effective_dry_run, notify_on_ok=notify_on_ok)
    )
    _render_outcome(outcome, dry_run=effective_dry_run)


@app.command()
def serve(
    config: Path = typer.Option(
        Path("config/targets.example.yaml"),
        "--config",
        "-c",
        help="巡查目标 YAML 配置文件路径（每轮自动热加载）",
    ),
    interval: float | None = typer.Option(
        None,
        "--interval",
        "-i",
        min=0.1,
        help="巡查周期（分钟），默认读取 PATROL_INTERVAL_MINUTES",
    ),
    host: str = typer.Option(
        "0.0.0.0",
        "--host",
        help="Web 控制台监听地址",
    ),
    port: int = typer.Option(
        8080,
        "--port",
        "-p",
        help="Web 控制台监听端口",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="仅执行采集与 AI 分析，不触发飞书/Webhook 通知",
    ),
    mock_ai: bool = typer.Option(
        False,
        "--mock-ai",
        help="使用本地规则 Mock 分析器（无需配置 LLM_API_KEY）",
    ),
    notify_on_ok: bool = typer.Option(
        False,
        "--notify-on-ok",
        help="即使所有检查正常也发送巡查摘要通知",
    ),
) -> None:
    """常驻定时巡查 + Web 控制台模式（适合 Docker 容器运行）。"""
    import uvicorn

    from inno_scout.web import create_app

    settings = AppSettings()
    effective_interval = interval if interval is not None else float(settings.patrol_interval_minutes)
    effective_dry_run = dry_run or settings.dry_run
    effective_mock_ai = mock_ai or settings.mock_ai

    web_app = create_app(
        config_path=config,
        interval_minutes=effective_interval,
        dry_run=effective_dry_run,
        mock_ai=effective_mock_ai,
        notify_on_ok=notify_on_ok,
        enable_scheduler=True,
        settings=settings,
    )
    console.print(
        f"[bold green]inno-scout server starting[/bold green] "
        f"on http://{host}:{port} (interval={effective_interval}m, mock_ai={effective_mock_ai})"
    )
    uvicorn.run(web_app, host=host, port=port, log_level=settings.log_level.lower())


@app.command()
def validate(
    config: Path = typer.Option(
        Path("config/targets.example.yaml"),
        "--config",
        "-c",
        help="巡查目标 YAML 配置文件路径",
    ),
) -> None:
    """校验巡查 YAML 配置文件是否合法。"""
    patrol_config = load_patrol_config(config)
    console.print(
        f"[green]Config valid[/green]: patrol_name='{patrol_config.patrol_name}', "
        f"services={len(patrol_config.services)}"
    )


@app.command("list-collectors")
def list_collectors() -> None:
    """列出当前已注册的巡查采集器。"""
    table = Table(title="Registered Collectors")
    table.add_column("Name")
    table.add_column("Category")
    table.add_column("Description")
    for c in DEFAULT_COLLECTORS:
        doc = (c.__class__.__doc__ or "").strip().splitlines()[0]
        table.add_row(c.name, c.category.value, doc)
    console.print(table)


@app.command()
def runner(
    server: str = typer.Option(
        ...,
        "--server",
        "-s",
        envvar="SCOUT_SERVER_URL",
        help="控制面地址（例如 http://localhost:3000 或 https://scout.company.com）",
    ),
    token: str = typer.Option(
        ...,
        "--token",
        "-t",
        envvar="RUNNER_TOKEN",
        help="控制面签发的 Runner Token（isr_...）",
    ),
    poll_seconds: float = typer.Option(
        10.0,
        "--poll-seconds",
        min=2.0,
        help="拉取任务与发送心跳的间隔秒数",
    ),
    once: bool = typer.Option(
        False,
        "--once",
        help="仅执行一轮心跳与任务拉取后退出",
    ),
) -> None:
    """启动远程 Target Runner（部署于目标内网，单向出网拉取巡查任务并上报观测）。"""
    from inno_scout.runners import TargetRunnerAgent

    agent = TargetRunnerAgent(
        server_url=server,
        token=token,
        poll_seconds=poll_seconds,
    )
    if once:
        processed = asyncio.run(agent.run_cycle())
        console.print(f"[green]Runner cycle done[/green]: processed={processed}")
    else:
        asyncio.run(agent.run_forever())


@app.command("project-sandbox")
def project_sandbox(
    request: Path = typer.Option(..., "--request", help="沙箱任务请求 JSON 路径（控制面写入）"),
    result: Path = typer.Option(..., "--result", help="巡查结果 JSON 输出路径"),
    data_root: Path = typer.Option(
        Path("/app/data"), "--data-root", help="共享数据根目录（沙箱容器内挂载卷的挂载点）"
    ),
) -> None:
    """在独立沙箱容器内执行一次项目巡查分析（由控制面 ProjectSandboxScheduler 拉起的一次性容器）。"""
    from inno_scout.projects.sandbox import run_project_sandbox_job

    exit_code = run_project_sandbox_job(request_path=request, result_path=result, data_root=data_root)
    raise typer.Exit(code=exit_code)
