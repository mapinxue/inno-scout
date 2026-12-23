from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any

from inno_scout.config import AppSettings
from inno_scout.projects.models import ProjectPlan, ProjectStatus
from inno_scout.projects.store import ProjectStore


def _make_app(tmp_path: Path, *, internal_token: str = "") -> Any:
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "standby_projects.db",
        internal_api_token=internal_token,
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


def _login(client: Any, internal_token: str = "") -> dict[str, str]:
    headers = {"X-Internal-Token": internal_token} if internal_token else {}
    resp = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "pw"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    session_headers = {"X-Session-Token": resp.json()["session_token"]}
    if internal_token:
        session_headers["X-Internal-Token"] = internal_token
    return session_headers


# ---------------------------------------------------------------------------
# Standby project creation: key generation + storage hygiene
# ---------------------------------------------------------------------------


def test_create_standby_project_generates_key_and_stores_only_hash(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)

        created = client.post(
            "/api/projects",
            json={"name": "外部告警研判", "execution_mode": "standby"},
            headers=headers,
        )
        assert created.status_code == 200, created.text
        body = created.json()
        project = body["project"]
        plaintext_key = body["standby_api_key"]
        pid = project["id"]

        assert plaintext_key.startswith("isk_")
        assert len(plaintext_key) == len("isk_") + 48
        assert body["invoke_path"] == f"/api/projects/{pid}/invoke"
        assert project["execution_mode"] == "standby"
        assert project["standby_api_key_prefix"] == plaintext_key[:12] + "..."

        # 普通 GET 只返回前缀，绝不暴露完整密钥或哈希
        fetched = client.get(f"/api/projects/{pid}", headers=headers)
        assert fetched.status_code == 200
        fetched_project = fetched.json()["project"]
        assert fetched_project["standby_api_key_prefix"] == plaintext_key[:12] + "..."
        assert plaintext_key not in fetched.text
        assert "standby_api_key_hash" not in fetched_project

        listed = client.get("/api/projects", headers=headers)
        assert plaintext_key not in listed.text

        # 默认（未指定 execution_mode）项目仍为 patrol，不生成密钥
        defaulted = client.post("/api/projects", json={"name": "默认巡查"}, headers=headers)
        assert defaulted.status_code == 200
        assert defaulted.json()["project"]["execution_mode"] == "patrol"
        assert "standby_api_key" not in defaulted.json()
        assert defaulted.json()["project"]["standby_api_key_prefix"] == ""

    # 直接检查 SQLite：只存 SHA-256 哈希 + 前缀，明文密钥不存在于库中
    db_path = app.state.runtime.settings.state_db_path
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
    assert row is not None
    assert row["execution_mode"] == "standby"
    assert row["standby_api_key_hash"] == hashlib.sha256(plaintext_key.encode()).hexdigest()
    assert row["standby_api_key_prefix"] == plaintext_key[:12] + "..."
    for column in row.keys():
        if column == "standby_api_key_prefix":
            continue
        value = row[column]
        if isinstance(value, str):
            assert plaintext_key not in value


# ---------------------------------------------------------------------------
# Patrol -> standby switch + key rotation
# ---------------------------------------------------------------------------


def test_switch_to_standby_auto_generates_key_and_rotate_invalidates_old(
    tmp_path: Path,
) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)

        created = client.post("/api/projects", json={"name": "切换守候"}, headers=headers)
        assert created.status_code == 200
        pid = created.json()["project"]["id"]
        assert created.json()["project"]["standby_api_key_prefix"] == ""

        switched = client.put(
            f"/api/projects/{pid}",
            json={"execution_mode": "standby"},
            headers=headers,
        )
        assert switched.status_code == 200, switched.text
        switched_body = switched.json()
        first_key = switched_body["standby_api_key"]
        assert first_key.startswith("isk_")
        assert switched_body["invoke_path"] == f"/api/projects/{pid}/invoke"
        assert switched_body["project"]["execution_mode"] == "standby"
        assert switched_body["project"]["standby_api_key_prefix"] == first_key[:12] + "..."

        # 再次 PUT（未变为空前缀）不会重复生成密钥
        updated_again = client.put(
            f"/api/projects/{pid}",
            json={"execution_mode": "standby", "goal": "新目标"},
            headers=headers,
        )
        assert updated_again.status_code == 200
        assert "standby_api_key" not in updated_again.json()

        # 轮换密钥
        rotated = client.post(f"/api/projects/{pid}/standby-key/rotate", headers=headers)
        assert rotated.status_code == 200, rotated.text
        rotated_body = rotated.json()
        second_key = rotated_body["standby_api_key"]
        assert second_key.startswith("isk_")
        assert second_key != first_key
        assert rotated_body["invoke_path"] == f"/api/projects/{pid}/invoke"
        assert rotated_body["project"]["standby_api_key_prefix"] == second_key[:12] + "..."

        # 旧密钥失效、新密钥生效
        store = ProjectStore(app.state.runtime.settings.state_db_path)
        assert store.verify_standby_key(pid, first_key) is None
        verified = store.verify_standby_key(pid, second_key)
        assert verified is not None and verified.id == pid

        # 旧密钥发起调用被 401 拒绝，新密钥成功
        old_resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "ping"},
            headers={"Authorization": f"Bearer {first_key}"},
        )
        assert old_resp.status_code == 401
        new_resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "ping"},
            headers={"Authorization": f"Bearer {second_key}"},
        )
        assert new_resp.status_code == 200, new_resp.text


# ---------------------------------------------------------------------------
# Scheduler exclusion: standby projects never auto-triggered
# ---------------------------------------------------------------------------


def test_list_due_projects_excludes_standby(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path / "due.db")
    plan = ProjectPlan(summary="值守计划", interval_minutes=15)

    patrol = store.create(name="巡查项目", execution_mode="patrol")
    standby = store.create(name="守候项目", execution_mode="standby")
    for project in (patrol, standby):
        store.save_plan(project.id, answers={}, plan=plan)
        store.set_status(project.id, ProjectStatus.ACTIVE, schedule_immediately=True)

    # 审计：两者都处于 active 且 next_run_at 已到期
    patrol_row = store.get(patrol.id)
    standby_row = store.get(standby.id)
    assert patrol_row is not None and patrol_row.status.value == "active"
    assert standby_row is not None and standby_row.status.value == "active"
    assert standby_row.next_run_at is not None

    due_ids = {p.id for p in store.list_due_projects()}
    assert patrol.id in due_ids
    assert standby.id not in due_ids
    # 兼容旧方法名，同样排除 standby
    assert standby.id not in {p.id for p in store.list_due_active_projects()}


# ---------------------------------------------------------------------------
# Invoke endpoint: auth behavior + middleware bypass + patrol rejection
# ---------------------------------------------------------------------------


def test_invoke_auth_errors_and_patrol_rejection(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)

        # 守候项目
        created = client.post(
            "/api/projects",
            json={"name": "守候鉴权", "execution_mode": "standby"},
            headers=headers,
        )
        assert created.status_code == 200
        pid = created.json()["project"]["id"]
        key = created.json()["standby_api_key"]

        # 缺少密钥 -> 401
        missing = client.post(f"/api/projects/{pid}/invoke", json={"input": "hi"})
        assert missing.status_code == 401

        # 错误密钥 -> 401
        wrong = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "hi"},
            headers={"Authorization": "Bearer isk_" + "0" * 48},
        )
        assert wrong.status_code == 401

        # 巡查模式项目 -> 400（即使带了合法会话或密钥）
        patrol = client.post("/api/projects", json={"name": "巡查项目"}, headers=headers)
        assert patrol.status_code == 200
        patrol_id = patrol.json()["project"]["id"]
        patrol_invoke = client.post(
            f"/api/projects/{patrol_id}/invoke",
            json={"input": "hi"},
            headers=headers,
        )
        assert patrol_invoke.status_code == 400
        assert "巡查模式" in patrol_invoke.json()["detail"]

        # 不存在的项目 -> 404
        assert client.post("/api/projects/99999/invoke", json={}).status_code == 404

        # 合法 Bearer 密钥成功（不依赖会话头）
        ok_resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "分析这条告警", "payload": {"alert": "cpu high"}},
            headers={"Authorization": f"Bearer {key}"},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        result = ok_resp.json()
        assert result["ok"] is True
        assert result["project_id"] == pid
        assert result["engine_used"] == "builtin"
        assert "summary" in result and "output" in result
        assert "mounted_knowledge" in result and "mounted_plugins" in result
        assert isinstance(result["duration_ms"], (int, float))

        # last_run_at 已更新
        store = ProjectStore(app.state.runtime.settings.state_db_path)
        refreshed = store.get(pid)
        assert refreshed is not None and refreshed.last_run_at is not None

        # 控制台会话（UI 测试调用）也可成功
        ui_resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "UI 测试调用"},
            headers=headers,
        )
        assert ui_resp.status_code == 200, ui_resp.text


def test_invoke_bearer_bypasses_internal_token_middleware(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    internal = "internal-secret-token"
    app = _make_app(tmp_path, internal_token=internal)
    with TestClient(app) as client:
        headers = _login(client, internal_token=internal)

        # 未携带内部令牌访问普通接口会被 403 拒绝
        assert client.get("/api/projects").status_code == 403

        created = client.post(
            "/api/projects",
            json={"name": "外部集成守候", "execution_mode": "standby", "goal": "研判告警"},
            headers=headers,
        )
        assert created.status_code == 200, created.text
        pid = created.json()["project"]["id"]
        key = created.json()["standby_api_key"]

        # 外部调用方仅带 Authorization: Bearer isk_...（无 X-Internal-Token / 会话）
        invoke_resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "检查磁盘", "payload": {"host": "web-01"}},
            headers={"Authorization": f"Bearer {key}"},
        )
        assert invoke_resp.status_code == 200, invoke_resp.text
        assert invoke_resp.json()["ok"] is True

        # 无效 Bearer 密钥同样绕过中间件进入端点，由端点返回 401
        bad_resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "x"},
            headers={"Authorization": "Bearer isk_" + "f" * 48},
        )
        assert bad_resp.status_code == 401


# ---------------------------------------------------------------------------
# Standby execution unit: mock mode with knowledge + plugin mounts
# ---------------------------------------------------------------------------


def test_execute_standby_invocation_mock_with_mounts(tmp_path: Path) -> None:
    import asyncio

    from inno_scout.knowledge import KnowledgeStore
    from inno_scout.plugins import PluginStore
    from inno_scout.projects.sandbox import StandbyInvokeRequest, execute_standby_invocation

    settings = AppSettings(state_db_path=tmp_path / "standby.db", mock_ai=True)
    store = ProjectStore(settings.state_db_path)
    project = store.create(
        name="守候挂载",
        goal="研判异常",
        knowledge_mounts=["ops/runbook.md"],
        execution_mode="standby",
    )
    knowledge_store = KnowledgeStore(tmp_path / "knowledge")
    knowledge_store.save_note(
        "ops/runbook.md",
        content="---\ntitle: 运维手册\n---\n\n磁盘告警时先检查 /var/log 目录占用。",
    )
    plugin_store = PluginStore(settings.state_db_path, master_secret="test-secret")

    result = asyncio.run(
        execute_standby_invocation(
            settings,
            project,
            StandbyInvokeRequest(input="磁盘满了", payload={"pct": 95}, context="prod"),
            knowledge_store=knowledge_store,
            plugin_store=plugin_store,
            mock_ai=True,
        )
    )
    assert result["ok"] is True
    assert result["project_id"] == project.id
    assert result["engine_used"] == "builtin"
    assert "磁盘满了" in result["output"]
    assert any(ref["path"] == "ops/runbook.md" for ref in result["mounted_knowledge"])
    assert result["mounted_plugins"] == []
    assert result["duration_ms"] >= 0
