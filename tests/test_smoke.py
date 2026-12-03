from __future__ import annotations

from pathlib import Path

import pytest

from inno_scout.analyzer.mock import MockAnalyzer
from inno_scout.collectors.base import BaseCollector
from inno_scout.config import PatrolConfig, PatrolDefaults, ServiceTarget, load_patrol_config
from inno_scout.models import CheckCategory, Finding, Observation, PatrolReport, Severity
from inno_scout.notifiers.base import BaseNotifier
from inno_scout.notifiers.feishu import FeishuNotifier
from inno_scout.notifiers.webhook import WebhookNotifier
from inno_scout.runner import PatrolRunner
from inno_scout.state.store import StateStore


class _StubCollector(BaseCollector):
    name = "stub"
    category = CheckCategory.HEALTH

    def __init__(self, observations: list[Observation]) -> None:
        self._observations = observations

    async def collect(self, target: ServiceTarget, defaults: PatrolDefaults) -> list[Observation]:
        return [o for o in self._observations if o.service == target.name]


class _MemoryNotifier(BaseNotifier):
    name = "memory"

    def __init__(self) -> None:
        self.sent: list[tuple[PatrolReport, list[Finding]]] = []

    async def send(self, report: PatrolReport, findings: list[Finding]) -> None:
        self.sent.append((report, findings))


def test_load_example_config() -> None:
    cfg = load_patrol_config(Path("config/targets.example.yaml"))
    assert cfg.patrol_name == "internal-services-patrol"
    assert len(cfg.services) == 2


@pytest.mark.asyncio
async def test_runner_pipeline_and_cooldown(tmp_path: Path) -> None:
    config = PatrolConfig(
        patrol_name="test-patrol",
        defaults=PatrolDefaults(cooldown_minutes=60),
        services=[
            ServiceTarget(name="auth-svc", owner="sec-team", base_url="https://auth.internal"),
        ],
    )
    observations = [
        Observation(
            service="auth-svc",
            owner="sec-team",
            category=CheckCategory.HEALTH,
            check_name="http_probe",
            passed=True,
            severity_hint=Severity.OK,
            summary="健康检查正常（HTTP 200, 42ms）",
            metrics={"status_code": 200, "latency_ms": 42},
        ),
        Observation(
            service="auth-svc",
            owner="sec-team",
            category=CheckCategory.SECURITY,
            check_name="tls_certificate",
            passed=False,
            severity_hint=Severity.WARNING,
            summary="TLS 证书即将过期，剩余 5 天",
            metrics={"days_left": 5},
        ),
    ]

    store = StateStore(tmp_path / "state.db")
    notifier = _MemoryNotifier()
    runner = PatrolRunner(
        collectors=[_StubCollector(observations)],
        analyzer=MockAnalyzer(),
        state_store=store,
        notifiers=[notifier],
    )

    # 第一次执行应触发告警通知
    first = await runner.run_once(config, dry_run=False)
    assert first.report.overall_severity == Severity.WARNING
    assert len(first.notified_findings) == 1
    assert first.suppressed_count == 0
    assert len(notifier.sent) == 1

    # 冷却期内再次执行应抑制重复告警
    second = await runner.run_once(config, dry_run=False)
    assert len(second.notified_findings) == 0
    assert second.suppressed_count == 1
    assert len(notifier.sent) == 1


def test_notifier_payload_builders() -> None:
    report = PatrolReport(
        patrol_name="smoke",
        overall_severity=Severity.CRITICAL,
        executive_summary="发现敏感路径暴露",
        findings=[
            Finding(
                service="billing-api",
                category=CheckCategory.SECURITY,
                severity=Severity.CRITICAL,
                title="敏感路径 /.env 可匿名访问",
                description="返回 HTTP 200",
                evidence=["GET /.env -> 200"],
                recommendation="立即在网关层屏蔽 /.env 访问并轮换密钥",
            )
        ],
        analyzer_name="test",
    )

    feishu = FeishuNotifier(webhook_url="https://open.feishu.cn/mock", secret="test-secret")
    feishu_payload = feishu.build_payload(report, report.findings)
    assert feishu_payload["msg_type"] == "interactive"
    assert feishu_payload["card"]["header"]["template"] == "red"
    assert "sign" in feishu_payload

    webhook = WebhookNotifier(url="https://alerts.internal/hook", bearer_token="tok")
    webhook_payload = webhook.build_payload(report, report.findings)
    assert webhook_payload["overall_severity"] == "critical"
    assert len(webhook_payload["findings"]) == 1


def test_web_app_endpoints_and_2fa_flow(tmp_path: Path) -> None:
    import pyotp
    from fastapi.testclient import TestClient

    from inno_scout.config import AppSettings
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "web_state.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="test-password-123",
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/api/status").status_code == 401

        # 1. 首次账密登录（未开 2FA）
        login_resp = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "test-password-123"},
        )
        assert login_resp.status_code == 200
        login_data = login_resp.json()
        assert login_data["requires_2fa"] is False
        session_token = login_data["session_token"]
        auth_headers = {"X-Session-Token": session_token}

        # 2. 登录后可访问受保护接口
        status_resp = client.get("/api/status", headers=auth_headers)
        assert status_resp.status_code == 200
        assert status_resp.json()["services_count"] == 2

        # 3. 发起 2FA 绑定并开启
        setup_resp = client.post("/api/auth/2fa/setup", headers=auth_headers)
        assert setup_resp.status_code == 200
        secret = setup_resp.json()["secret"]
        assert setup_resp.json()["qr_data_uri"].startswith("data:image/svg+xml")

        code = pyotp.TOTP(secret).now()
        enable_resp = client.post(
            "/api/auth/2fa/enable",
            json={"code": code},
            headers=auth_headers,
        )
        assert enable_resp.status_code == 200
        recovery_codes = enable_resp.json()["recovery_codes"]
        assert len(recovery_codes) == 8

        # 4. 退出后重新登录，必须触发 2FA 两步校验
        assert client.post("/api/auth/logout", headers=auth_headers).status_code == 200
        assert client.get("/api/status", headers=auth_headers).status_code == 401

        step1 = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "test-password-123"},
        )
        assert step1.status_code == 200
        assert step1.json()["requires_2fa"] is True
        challenge_token = step1.json()["challenge_token"]

        # 5. 使用一次性恢复码完成 2FA 登录
        step2 = client.post(
            "/api/auth/verify-2fa",
            json={"challenge_token": challenge_token, "code": recovery_codes[0]},
        )
        assert step2.status_code == 200
        new_session = step2.json()["session_token"]
        me_resp = client.get("/api/auth/me", headers={"X-Session-Token": new_session})
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["totp_enabled"] is True


def test_web_app_internal_token_guard(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.config import AppSettings
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "guarded_state.db",
        internal_api_token="super-secret-token",
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/status").status_code == 403
        assert client.get("/api/status", headers={"X-Internal-Token": "wrong"}).status_code == 403
        # 携带正确 Internal Token 但未登录 -> 返回 401
        unauth_resp = client.get("/api/status", headers={"X-Internal-Token": "super-secret-token"})
        assert unauth_resp.status_code == 401
