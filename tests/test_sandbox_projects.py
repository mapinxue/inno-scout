from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from inno_scout.config import AppSettings
from inno_scout.models import PatrolReport
from inno_scout.projects.sandbox import (
    ProjectSandboxExecutor,
    ProjectSandboxRequest,
    ProjectSandboxScheduler,
    run_project_sandbox_job,
)
from inno_scout.projects.store import ProjectStore


def _make_app(tmp_path: Path) -> Any:
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "sandbox_projects.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="pw",
        mock_ai=True,
        sandbox_mode="process",
        sandbox_max_concurrent=2,
    )
    return create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )


def _login(client: Any) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    assert resp.status_code == 200
    return {"X-Session-Token": resp.json()["session_token"]}


# ---------------------------------------------------------------------------
# API: engines / sandbox queue
# ---------------------------------------------------------------------------


def test_engines_and_sandbox_queue_endpoints(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/engines").status_code == 401
        assert client.get("/api/sandbox/queue").status_code == 401
        headers = _login(client)

        engines_resp = client.get("/api/engines", headers=headers)
        assert engines_resp.status_code == 200
        engines = engines_resp.json()["engines"]
        kinds = [item["kind"] for item in engines]
        assert kinds == ["builtin", "codex", "claude_code"]
        builtin = engines[0]
        assert builtin["available"] is True
        assert builtin["default"] is True
        for item in engines[1:]:
            assert set(item) >= {"kind", "available", "version", "detail", "label"}
            assert item["default"] is False

        queue_resp = client.get("/api/sandbox/queue", headers=headers)
        assert queue_resp.status_code == 200
        snapshot = queue_resp.json()
        assert snapshot["max_concurrency"] == 2
        assert snapshot["running"] == []
        assert snapshot["queued"] == []
        assert "backend" in snapshot
        assert "docker_ready" in snapshot


# ---------------------------------------------------------------------------
# Project runtime_engine: API + persistence + migration
# ---------------------------------------------------------------------------


def test_project_runtime_engine_api_and_migration(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)

        created = client.post(
            "/api/projects",
            json={"name": "编码引擎项目", "runtime_engine": "codex"},
            headers=headers,
        )
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        assert project["runtime_engine"] == "codex"
        pid = project["id"]

        defaulted = client.post(
            "/api/projects",
            json={"name": "默认引擎项目"},
            headers=headers,
        )
        assert defaulted.status_code == 200
        assert defaulted.json()["project"]["runtime_engine"] == "builtin"

        updated = client.put(
            f"/api/projects/{pid}",
            json={"runtime_engine": "claude_code"},
            headers=headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["project"]["runtime_engine"] == "claude_code"

        bad = client.post(
            "/api/projects",
            json={"name": "非法引擎", "runtime_engine": "unknown"},
            headers=headers,
        )
        assert bad.status_code == 400
        bad_update = client.put(
            f"/api/projects/{pid}",
            json={"runtime_engine": "unknown"},
            headers=headers,
        )
        assert bad_update.status_code == 400

        # SQLite 持久化
        store = ProjectStore(app.state.runtime.settings.state_db_path)
        stored = store.get(pid)
        assert stored is not None and stored.runtime_engine == "claude_code"

    # 旧库迁移：缺少 runtime_engine 列时自动补齐
    legacy_db = tmp_path / "legacy_projects.db"
    with sqlite3.connect(legacy_db) as conn:
        conn.execute(
            """
            CREATE TABLE projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'ops_patrol',
                goal TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                intake_questions_json TEXT NOT NULL DEFAULT '[]',
                intake_answers_json TEXT NOT NULL DEFAULT '{}',
                plan_json TEXT,
                notification_json TEXT NOT NULL DEFAULT '{}',
                knowledge_mounts_json TEXT NOT NULL DEFAULT '[]',
                runner_id INTEGER,
                last_run_at TEXT,
                next_run_at TEXT,
                last_severity TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO projects (name, created_at, updated_at)
            VALUES ('旧项目', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """
        )
    legacy_store = ProjectStore(legacy_db)
    cols = {
        row[1]
        for row in sqlite3.connect(legacy_db).execute("PRAGMA table_info(projects)").fetchall()
    }
    assert "runtime_engine" in cols
    old = legacy_store.list_all()[0]
    assert old.runtime_engine == "builtin"
    migrated = legacy_store.update_project(old.id, runtime_engine="codex")
    assert migrated is not None and migrated.runtime_engine == "codex"


# ---------------------------------------------------------------------------
# ProjectSandboxScheduler: bounded concurrency + FIFO + snapshot
# ---------------------------------------------------------------------------


async def test_sandbox_scheduler_bounded_concurrency_fifo(tmp_path: Path) -> None:
    settings = AppSettings(
        state_db_path=tmp_path / "queue.db",
        mock_ai=True,
        sandbox_mode="process",
        sandbox_max_concurrent=2,
    )
    executor = ProjectSandboxExecutor(settings, mock_ai=True, data_root=tmp_path)
    scheduler = ProjectSandboxScheduler(executor, max_concurrency=2)
    scheduler.start()
    try:
        active = 0
        max_active = 0
        started: list[int] = []
        snapshots: list[dict[str, Any]] = []

        async def _task(project_id: int, slot: str) -> int:
            nonlocal active, max_active
            started.append(project_id)
            active += 1
            max_active = max(max_active, active)
            snapshots.append(scheduler.snapshot())
            await asyncio.sleep(0.03)
            active -= 1
            return project_id * 10

        futures = [scheduler.enqueue(i, lambda slot, i=i: _task(i, slot)) for i in range(6)]
        results = await asyncio.gather(*futures)
        assert results == [0, 10, 20, 30, 40, 50]
        assert max_active <= 2
        assert started == [0, 1, 2, 3, 4, 5]  # FIFO
        for snap in snapshots:
            assert len(snap["running"]) <= 2
            for item in snap["running"]:
                assert item["slot"] in {"sandbox-1", "sandbox-2"}

        after = scheduler.snapshot()
        assert after["running"] == []
        assert after["queued"] == []
        assert after["max_concurrency"] == 2
    finally:
        await scheduler.stop()


# ---------------------------------------------------------------------------
# ProjectSandboxExecutor: docker sandbox command
# ---------------------------------------------------------------------------


def test_build_docker_sandbox_command_mock_ai_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MOCK_AI", "false")
    monkeypatch.setenv("LLM_API_KEY", "sk-env-key")
    settings = AppSettings(
        state_db_path=tmp_path / "docker.db",
        sandbox_volume="scout_data",
        sandbox_image="inno-scout:test",
        sandbox_memory="1g",
        sandbox_cpus="1.0",
    )
    executor = ProjectSandboxExecutor(settings, mock_ai=True, data_root=tmp_path)
    cmd = executor.build_docker_sandbox_command(
        project_id=7,
        request_rel=".sandbox/req.json",
        result_rel=".sandbox/res.json",
        container_name="inno-scout-proj-7-abc",
    )
    assert cmd[:3] == ["docker", "run", "--rm"]
    assert "project-sandbox" in cmd
    assert cmd[cmd.index("project-sandbox") - 1] == "inno-scout:test"
    assert "--data-root" in cmd and "/app/data" in cmd
    assert "--request" in cmd and "/app/data/.sandbox/req.json" in cmd
    assert "--result" in cmd and "/app/data/.sandbox/res.json" in cmd
    assert "scout_data:/app/data" in cmd
    assert "MOCK_AI=true" in cmd
    assert "MOCK_AI=false" not in cmd
    assert "LLM_API_KEY=sk-env-key" in cmd
    assert "--memory" in cmd and "1g" in cmd
    assert "--cpus" in cmd and "1.0" in cmd
    assert "inno-scout.project-id=7" in cmd

    # 非 mock 模式下保留环境变量中的 MOCK_AI=false
    executor_live = ProjectSandboxExecutor(settings, mock_ai=False, data_root=tmp_path)
    cmd_live = executor_live.build_docker_sandbox_command(
        project_id=7,
        request_rel="r.json",
        result_rel="s.json",
        container_name="c",
    )
    assert "MOCK_AI=false" in cmd_live
    assert "MOCK_AI=true" not in cmd_live


# ---------------------------------------------------------------------------
# run_project_sandbox_job round-trip
# ---------------------------------------------------------------------------


def test_run_project_sandbox_job_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MOCK_AI", "true")
    monkeypatch.setenv("LLM_API_KEY", "")
    data_root = tmp_path / "data"
    data_root.mkdir()
    request_path = data_root / "request.json"
    result_path = data_root / "result.json"
    request_path.write_text(
        json.dumps(
            {
                "project_id": 1,
                "project_name": "订单服务值守",
                "goal": "监控订单服务",
                "runtime_engine": "builtin",
                "patrol_config": {
                    "patrol_name": "订单服务值守",
                    "services": [],
                },
                "output_spec": {"language": "zh"},
                "knowledge_context": "### [Knowledge: ops/prod.md]\n服务器 10.0.0.8",
                "observations": [
                    {
                        "service": "order-api",
                        "owner": "sre-team",
                        "category": "health",
                        "check_name": "http_probe",
                        "passed": False,
                        "severity_hint": "critical",
                        "summary": "HTTP 502",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    exit_code = run_project_sandbox_job(
        request_path=request_path, result_path=result_path, data_root=data_root
    )
    assert exit_code == 0
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    report = PatrolReport.model_validate(payload["report"])
    assert report.patrol_name == "订单服务值守"
    assert report.overall_severity.value == "critical"
    assert len(report.findings) == 1

    # 非法请求 -> 结果文件写出错误并以非 0 退出
    bad_result = data_root / "bad_result.json"
    bad_request = data_root / "bad_request.json"
    bad_request.write_text("{}", encoding="utf-8")
    assert (
        run_project_sandbox_job(
            request_path=bad_request, result_path=bad_result, data_root=data_root
        )
        == 1
    )
    bad_payload = json.loads(bad_result.read_text(encoding="utf-8"))
    assert bad_payload["ok"] is False and bad_payload["error"]


def test_execute_project_analysis_cli_engine_mock_offline(tmp_path: Path) -> None:
    from inno_scout.projects.sandbox import execute_project_analysis

    settings = AppSettings(state_db_path=tmp_path / "offline.db", mock_ai=True)
    req = ProjectSandboxRequest(
        project_id=2,
        project_name="离线引擎项目",
        runtime_engine="codex",
        patrol_config={"services": []},
        observations=[],
    )
    report = asyncio.run(execute_project_analysis(settings, req, mock_ai=True))
    assert report.patrol_name == "离线引擎项目"
    assert "codex" in report.analyzer_name
    assert isinstance(report, PatrolReport)


# ---------------------------------------------------------------------------
# POST /api/projects/{id}/run through sandbox queue + knowledge mounts
# ---------------------------------------------------------------------------


def test_project_run_through_sandbox_queue_with_engine_and_knowledge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    runtime = app.state.runtime
    captured: list[ProjectSandboxRequest] = []

    original_execute = runtime.sandbox_executor.execute

    async def _capture_execute(req: ProjectSandboxRequest, slot: str = "process") -> PatrolReport:
        captured.append(req)
        return await original_execute(req, slot=slot)

    monkeypatch.setattr(runtime.sandbox_executor, "execute", _capture_execute)

    with TestClient(app) as client:
        headers = _login(client)

        client.put(
            "/api/knowledge/notes",
            json={
                "path": "ops/servers/prod.md",
                "content": "---\ntitle: 生产服务器\n---\n\n订单服务部署在 10.0.0.8。",
            },
            headers=headers,
        )
        created = client.post(
            "/api/projects",
            json={
                "name": "订单服务值守",
                "goal": "监控订单服务健康",
                "runtime_engine": "claude_code",
                "knowledge_mounts": ["ops/servers/prod.md"],
            },
            headers=headers,
        )
        assert created.status_code == 200, created.text
        pid = created.json()["project"]["id"]

        plan_resp = client.post(
            f"/api/projects/{pid}/plan",
            json={
                "answers": {
                    "services": "order-api|https://example.com|/health",
                    "interval_minutes": "10",
                }
            },
            headers=headers,
        )
        assert plan_resp.status_code == 200, plan_resp.text

        run_resp = client.post(
            f"/api/projects/{pid}/run",
            json={"dry_run": True},
            headers=headers,
        )
        assert run_resp.status_code == 200, run_resp.text
        body = run_resp.json()
        assert body["dispatched"] is False
        assert body["runtime_engine"] == "claude_code"
        assert body["run"] is not None
        assert body["run"]["project_id"] == pid
        assert body["project"]["runtime_engine"] == "claude_code"

        assert len(captured) == 1
        req = captured[0]
        assert req.project_id == pid
        assert req.project_name == "订单服务值守"
        assert req.runtime_engine == "claude_code"
        assert req.dry_run is True
        assert "`ops/servers/prod.md`" in req.knowledge_context
        assert "### [Knowledge:" not in req.knowledge_context
        assert req.knowledge_mounts == ["ops/servers/prod.md"]
        assert req.patrol_config["services"][0]["name"] == "order-api"

        queue_snapshot = client.get("/api/sandbox/queue", headers=headers).json()
        assert queue_snapshot["running"] == []
        assert queue_snapshot["queued"] == []
