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


def test_project_autoloop_wizard_flow(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.config import AppSettings
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "projects_state.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="pw",
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        headers = {"X-Session-Token": login.json()["session_token"]}

        # 1. 新建项目
        created = client.post(
            "/api/projects",
            json={"name": "核心交易运维助手", "role": "ops_patrol", "goal": ""},
            headers=headers,
        )
        assert created.status_code == 200
        pid = created.json()["project"]["id"]
        assert created.json()["project"]["status"] == "draft"

        # 2. 输入目标 -> AI 索取所需信息
        intake = client.post(
            f"/api/projects/{pid}/intake",
            json={"goal": "监控内部用户与订单服务的健康状态与 TLS 证书安全"},
            headers=headers,
        )
        assert intake.status_code == 200
        questions = intake.json()["project"]["intake_questions"]
        assert len(questions) >= 4
        assert intake.json()["project"]["status"] == "intake"

        # 3. 填写信息 -> AI 定制巡查行程与输出要求
        planned = client.post(
            f"/api/projects/{pid}/plan",
            json={
                "answers": {
                    "services": "user-api|https://example.com|/health\norder-api|https://example.org|/ping",
                    "owner": "sre-team",
                    "interval_minutes": "10",
                    "latency_warn_ms": "1200",
                    "security_level": "standard",
                    "output_requirement": "仅在 Warning 以上告警",
                }
            },
            headers=headers,
        )
        assert planned.status_code == 200
        proj = planned.json()["project"]
        assert proj["status"] == "planning"
        assert proj["plan"]["interval_minutes"] == 10
        assert len(proj["plan"]["patrol_config"]["services"]) == 2

        # 4. 人工限定行程 + 配置通知
        proj["plan"]["interval_minutes"] = 5
        updated = client.put(
            f"/api/projects/{pid}/plan",
            json={
                "plan": proj["plan"],
                "notification": {
                    "feishu_webhook_url": "https://open.feishu.cn/mock",
                    "feishu_webhook_secret": "",
                    "generic_webhook_url": "",
                    "generic_webhook_token": "",
                    "cooldown_minutes": 30,
                },
            },
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["project"]["plan"]["interval_minutes"] == 5
        assert updated.json()["project"]["notification"]["cooldown_minutes"] == 30

        # 5. 列表与删除
        listed = client.get("/api/projects", headers=headers)
        assert len(listed.json()["projects"]) == 1
        assert client.delete(f"/api/projects/{pid}", headers=headers).status_code == 200


def test_target_runner_dispatch_and_report_flow(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.config import AppSettings
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "runner_flow.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="pw",
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        admin_headers = {"X-Session-Token": login.json()["session_token"]}

        # 1. 注册一个远程 Target Runner
        reg = client.post(
            "/api/runners",
            json={"name": "prod-vpc-shanghai", "description": "内网 VPC 探针"},
            headers=admin_headers,
        )
        assert reg.status_code == 200
        runner_id = reg.json()["runner"]["id"]
        runner_token = reg.json()["token"]
        assert runner_token.startswith("isr_")
        runner_headers = {"Authorization": f"Bearer {runner_token}"}

        # 2. Runner 心跳上线
        hb = client.post(
            "/api/runner-agent/heartbeat",
            json={"hostname": "vpc-node-01", "version": "0.1.0", "capabilities": ["http_health"]},
            headers=runner_headers,
        )
        assert hb.status_code == 200
        assert hb.json()["runner"]["status"] == "online"

        # 3. 创建项目 -> 规划行程 -> 绑定该 Runner
        pid = client.post(
            "/api/projects",
            json={"name": "内网支付巡查", "role": "ops_patrol", "goal": "巡查内网支付接口"},
            headers=admin_headers,
        ).json()["project"]["id"]
        plan_resp = client.post(
            f"/api/projects/{pid}/plan",
            json={"answers": {"services": "pay-core|http://10.0.1.12:8080|/health", "interval_minutes": "5"}},
            headers=admin_headers,
        )
        plan = plan_resp.json()["project"]["plan"]
        bind = client.put(
            f"/api/projects/{pid}/plan",
            json={"plan": plan, "runner_id": runner_id, "update_runner": True},
            headers=admin_headers,
        )
        assert bind.status_code == 200
        assert bind.json()["project"]["runner_id"] == runner_id

        # 4. 触发巡查 -> 控制面入队派发给 Runner
        dispatch = client.post(f"/api/projects/{pid}/run", json={"dry_run": True}, headers=admin_headers)
        assert dispatch.status_code == 200
        assert dispatch.json()["dispatched"] is True
        task_id = dispatch.json()["task_id"]

        # 5. Runner 拉取任务
        poll = client.post("/api/runner-agent/poll", headers=runner_headers)
        assert poll.status_code == 200
        tasks = poll.json()["tasks"]
        assert len(tasks) == 1
        assert tasks[0]["id"] == task_id

        # 6. Runner 上报内网采集到的 Observations -> 控制面 AI 研判入库
        report = client.post(
            f"/api/runner-agent/tasks/{task_id}/report",
            json={
                "observations": [
                    {
                        "service": "pay-core",
                        "owner": "sre-team",
                        "category": "health",
                        "check_name": "http_probe",
                        "passed": False,
                        "severity_hint": "critical",
                        "summary": "内网接口返回 HTTP 502",
                        "metrics": {"status_code": 502, "latency_ms": 120},
                        "details": {"url": "http://10.0.1.12:8080/health"},
                    }
                ]
            },
            headers=runner_headers,
        )
        assert report.status_code == 200
        assert report.json()["overall_severity"] == "critical"

        # 7. 项目最新巡查记录中可查到该次远程 Runner 报告
        latest = client.get(f"/api/projects/{pid}/runs/latest", headers=admin_headers)
        assert latest.status_code == 200
        assert latest.json()["run"]["overall_severity"] == "critical"
        assert len(latest.json()["run"]["observations"]) == 1


def test_plugin_management_env_and_execution(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.config import AppSettings
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "plugins.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="pw",
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        headers = {"X-Session-Token": login.json()["session_token"]}

        # 1. 列表包含默认示例插件与运行环境状态
        listed = client.get("/api/plugins", headers=headers)
        assert listed.status_code == 200
        assert len(listed.json()["plugins"]) >= 2
        assert listed.json()["runtime_env"]["python_available"] is True

        # 2. 创建自定义 Python 插件
        created = client.post(
            "/api/plugins",
            json={
                "name": "Echo Env Python",
                "runtime": "python",
                "plugin_md": "# Echo Env\nTest plugin",
                "script_code": (
                    "import json, os\n"
                    "inp = json.loads(os.environ.get('PLUGIN_INPUT_JSON', '{}'))\n"
                    "print(json.dumps({\n"
                    "  'secret': os.environ.get('MY_API_KEY'),\n"
                    "  'plain': os.environ.get('TARGET_REGION'),\n"
                    "  'leaked_admin': os.environ.get('ADMIN_PASSWORD'),\n"
                    "  'echo': inp.get('ping')\n"
                    "}))\n"
                ),
            },
            headers=headers,
        )
        assert created.status_code == 200
        pid = created.json()["plugin"]["id"]

        # 3. 写入敏感环境变量（脱敏）和普通环境变量（明文）
        sec_resp = client.post(
            f"/api/plugins/{pid}/secrets",
            json={"key_name": "MY_API_KEY", "value": "sk-secret-value-999", "is_secret": True},
            headers=headers,
        )
        assert sec_resp.status_code == 200
        plain_resp = client.post(
            f"/api/plugins/{pid}/secrets",
            json={"key_name": "TARGET_REGION", "value": "cn-shanghai", "is_secret": False},
            headers=headers,
        )
        assert plain_resp.status_code == 200
        secrets_by_key = {s["key_name"]: s for s in plain_resp.json()["plugin"]["secrets"]}
        assert secrets_by_key["MY_API_KEY"]["masked_value"] != "sk-secret-value-999"
        assert secrets_by_key["MY_API_KEY"]["is_secret"] is True
        assert secrets_by_key["TARGET_REGION"]["masked_value"] == "cn-shanghai"
        assert secrets_by_key["TARGET_REGION"]["is_secret"] is False

        # 4. 在线试跑 Python 插件：验证注入了插件环境变量、未泄露主进程密钥
        run_resp = client.post(
            f"/api/plugins/{pid}/test",
            json={"input_payload": {"ping": "pong"}},
            headers=headers,
        )
        assert run_resp.status_code == 200
        res = run_resp.json()["result"]
        assert res["ok"] is True
        assert res["parsed_json"] == {
            "secret": "sk-secret-value-999",
            "plain": "cn-shanghai",
            "leaked_admin": None,
            "echo": "pong",
        }


def test_admin_user_management_and_rbac(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.config import AppSettings
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "rbac.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="admin-password",
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        # 1. admin 登录并创建 member 用户 alice
        admin_login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "admin-password"},
        )
        assert admin_login.status_code == 200
        admin_id = admin_login.json()["user"]["id"]
        admin_headers = {"X-Session-Token": admin_login.json()["session_token"]}

        created = client.post(
            "/api/users",
            json={
                "username": "alice",
                "display_name": "Alice SRE",
                "password": "alice-password",
                "role": "member",
            },
            headers=admin_headers,
        )
        assert created.status_code == 200
        alice_id = created.json()["user"]["id"]

        # 2. alice 登录成功，但访问 /api/users 必须被 403 拦截
        alice_login = client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "alice-password"},
        )
        assert alice_login.status_code == 200
        alice_headers = {"X-Session-Token": alice_login.json()["session_token"]}
        assert client.get("/api/users", headers=alice_headers).status_code == 403

        # 3. admin 停用 alice -> 旧会话立即失效 (401) 且无法重新登录 (403)
        disable = client.put(
            f"/api/users/{alice_id}",
            json={"is_active": False},
            headers=admin_headers,
        )
        assert disable.status_code == 200
        assert client.get("/api/auth/me", headers=alice_headers).status_code == 401
        assert (
            client.post(
                "/api/auth/login",
                json={"username": "alice", "password": "alice-password"},
            ).status_code
            == 403
        )

        # 4. admin 启用并重置密码 -> 新密码登录成功
        assert client.put(f"/api/users/{alice_id}", json={"is_active": True}, headers=admin_headers).status_code == 200
        assert (
            client.post(
                f"/api/users/{alice_id}/reset-password",
                json={"new_password": "new-alice-pw"},
                headers=admin_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/auth/login",
                json={"username": "alice", "password": "new-alice-pw"},
            ).status_code
            == 200
        )

        # 5. 不能删除自己，可删除 alice
        assert client.delete(f"/api/users/{admin_id}", headers=admin_headers).status_code == 400
        assert client.delete(f"/api/users/{alice_id}", headers=admin_headers).status_code == 200
