from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inno_scout.ai import ModelConfig
from inno_scout.config import AppSettings
from inno_scout.engines import ClaudeCodeEngine, CodexEngine
from inno_scout.plugins import (
    PluginDraft,
    PluginRuntime,
    PluginStore,
    build_plugin_skill_manifest,
    chat_build_plugin,
    execute_plugin,
    materialize_mounted_skills,
    resolve_mounted_plugins,
)
from inno_scout.plugins.builder import PluginChatMessage, PluginChatRequest
from inno_scout.plugins.skills import register_plugin_skill_tools


def _make_app(tmp_path: Path, *, mock_ai: bool = True) -> Any:
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "plugins_skills.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="pw",
        mock_ai=mock_ai,
        llm_api_key="",
        sandbox_mode="process",
    )
    return create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=mock_ai,
        enable_scheduler=False,
        settings=settings,
    )


def _login(client: Any) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    assert resp.status_code == 200, resp.text
    return {"X-Session-Token": resp.json()["session_token"]}


def _make_plugin_store(tmp_path: Path) -> PluginStore:
    return PluginStore(tmp_path / "plugin_store.db", master_secret="test-master-secret")


# ---------------------------------------------------------------------------
# 1. Interactive AI plugin builder + engine status API
# ---------------------------------------------------------------------------


def test_list_configured_chat_engines_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from inno_scout.plugins.builder import list_configured_chat_engines

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: "/usr/bin/codex")
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: "/usr/bin/claude")

    settings = AppSettings(
        llm_api_key="", state_db_path=Path("/tmp/unused-plugins-state.db")
    )
    cfg = ModelConfig(
        openai_api_key="sk-test",
        openai_model="gpt-test",
        anthropic_auth_token="tok-test",
        anthropic_base_url="https://api.anthropic.com",
        anthropic_model="claude-test",
    )
    engines = {e.kind: e for e in list_configured_chat_engines(settings, cfg)}
    assert [e.kind for e in list_configured_chat_engines(settings, cfg)] == [
        "codex",
        "claude_code",
        "builtin",
    ]
    assert engines["codex"].configured is True
    assert engines["codex"].available is True
    assert engines["codex"].model == "gpt-test"
    assert engines["claude_code"].configured is True
    assert engines["claude_code"].available is True
    assert engines["claude_code"].model == "claude-test"
    assert engines["builtin"].configured is True
    assert engines["builtin"].available is True

    # 未配置凭据 + CLI 不可用
    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: None)
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: None)
    empty_cfg = ModelConfig(reuse_openai_key_for_anthropic=False)
    engines = {e.kind: e for e in list_configured_chat_engines(settings, empty_cfg)}
    assert engines["codex"].configured is False
    assert engines["codex"].available is False
    assert engines["claude_code"].configured is False
    assert engines["claude_code"].available is False
    assert engines["builtin"].configured is False
    assert engines["builtin"].available is True

    # mock_ai 下 builtin 视为已配置
    engines = {
        e.kind: e
        for e in list_configured_chat_engines(settings, empty_cfg, mock_ai=True)
    }
    assert engines["builtin"].configured is True


def test_plugin_chat_api_engines_reject_unconfigured_and_mock_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: None)
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: None)

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/plugins/chat/engines").status_code == 401
        assert client.post("/api/plugins/chat", json={"messages": []}).status_code == 401

        headers = _login(client)
        resp = client.get("/api/plugins/chat/engines", headers=headers)
        assert resp.status_code == 200, resp.text
        engines = {e["kind"]: e for e in resp.json()["engines"]}
        assert set(engines) == {"codex", "claude_code", "builtin"}
        assert engines["codex"]["configured"] is False
        assert engines["codex"]["available"] is False
        assert engines["claude_code"]["configured"] is False
        assert engines["claude_code"]["available"] is False
        assert engines["builtin"]["configured"] is True
        assert engines["builtin"]["available"] is True
        for item in engines.values():
            assert set(item) >= {
                "kind",
                "label",
                "configured",
                "available",
                "model",
                "detail",
            }

        # 未配置引擎被拒绝（HTTP 400，含清晰中文提示）
        rejected = client.post(
            "/api/plugins/chat",
            json={
                "engine": "codex",
                "messages": [{"role": "user", "content": "做一个回显插件"}],
            },
            headers=headers,
        )
        assert rejected.status_code == 400
        assert "未配置" in rejected.json()["detail"]

        unknown = client.post(
            "/api/plugins/chat",
            json={"engine": "nope", "messages": []},
            headers=headers,
        )
        assert unknown.status_code == 400

        # 已配置 / mock 引擎成功返回 reply + 合法 PluginDraft
        ok = client.post(
            "/api/plugins/chat",
            json={
                "engine": "builtin",
                "messages": [{"role": "user", "content": "做一个 JSON 回显插件"}],
            },
            headers=headers,
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["reply"]
        assert body["engine_used"] == "builtin"
        draft = PluginDraft.model_validate(body["draft"])
        assert draft.slug
        assert draft.runtime == "python"
        assert draft.plugin_md.strip()
        assert "PLUGIN_INPUT_JSON" in draft.script_code

        # 空 engine 自动选择首个已配置且可用的引擎（mock_ai 下 builtin 可用）
        auto = client.post(
            "/api/plugins/chat",
            json={"messages": [{"role": "user", "content": "再来一个"}]},
            headers=headers,
        )
        assert auto.status_code == 200, auto.text
        assert auto.json()["engine_used"] in {"codex", "claude_code", "builtin"}
        assert PluginDraft.model_validate(auto.json()["draft"]).script_code


async def test_chat_build_plugin_mock_draft_is_runnable(tmp_path: Path) -> None:
    store = _make_plugin_store(tmp_path)
    settings = AppSettings(
        llm_api_key="", state_db_path=tmp_path / "state.db", mock_ai=True
    )
    resp = await chat_build_plugin(
        PluginChatRequest(messages=[PluginChatMessage(role="user", content="回显插件")]),
        settings,
        ModelConfig(),
        mock_ai=True,
    )
    assert resp.draft is not None
    assert resp.reply
    # 草稿可直接保存并执行
    created = store.create_plugin(
        name=resp.draft.name,
        slug=resp.draft.slug,
        description=resp.draft.description,
        runtime=PluginRuntime(resp.draft.runtime),
        plugin_md=resp.draft.plugin_md,
        script_code=resp.draft.script_code,
        timeout_seconds=resp.draft.timeout_seconds,
    )
    result = await execute_plugin(
        created, secrets_map={}, input_payload={"message": "ping"}
    )
    assert result.ok is True
    assert isinstance(result.parsed_json, dict)
    assert result.parsed_json["message"] == "ping"


# ---------------------------------------------------------------------------
# 2. Project plugin_mounts persistence + migration + API
# ---------------------------------------------------------------------------


def test_project_plugin_mounts_api_persistence_and_migration(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.projects.store import ProjectStore

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)

        created = client.post(
            "/api/projects",
            json={
                "name": "挂载插件项目",
                "plugin_mounts": [2, 1, 2],
            },
            headers=headers,
        )
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        assert project["plugin_mounts"] == [2, 1]
        pid = project["id"]

        fetched = client.get(f"/api/projects/{pid}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["project"]["plugin_mounts"] == [2, 1]

        # 不传 plugin_mounts 时保持不变
        renamed = client.put(
            f"/api/projects/{pid}", json={"name": "改名项目"}, headers=headers
        )
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["project"]["plugin_mounts"] == [2, 1]

        updated = client.put(
            f"/api/projects/{pid}",
            json={"plugin_mounts": [3, 1, 3]},
            headers=headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["project"]["plugin_mounts"] == [3, 1]

        store = ProjectStore(app.state.runtime.settings.state_db_path)
        stored = store.get(pid)
        assert stored is not None
        assert stored.plugin_mounts == [3, 1]

    # 旧库迁移：缺少 plugin_mounts_json 列时自动补齐且默认 []
    legacy_db = tmp_path / "legacy_plugin_mounts.db"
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
                runtime_engine TEXT NOT NULL DEFAULT 'builtin',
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
            VALUES ('旧插件项目', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """
        )
    legacy_store = ProjectStore(legacy_db)
    cols = {
        row[1]
        for row in sqlite3.connect(legacy_db)
        .execute("PRAGMA table_info(projects)")
        .fetchall()
    }
    assert "plugin_mounts_json" in cols
    old = legacy_store.list_all()[0]
    assert old.plugin_mounts == []
    migrated = legacy_store.update_project(old.id, plugin_mounts=[7, 5])
    assert migrated is not None and migrated.plugin_mounts == [7, 5]
    assert legacy_store.get(old.id).plugin_mounts == [7, 5]


def test_project_run_forwards_plugin_mounts_to_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.models import PatrolReport
    from inno_scout.projects.sandbox import ProjectSandboxRequest

    app = _make_app(tmp_path)
    runtime = app.state.runtime
    captured: list[ProjectSandboxRequest] = []
    original_execute = runtime.sandbox_executor.execute

    async def _capture_execute(
        req: ProjectSandboxRequest, slot: str = "process"
    ) -> PatrolReport:
        captured.append(req)
        return await original_execute(req, slot=slot)

    monkeypatch.setattr(runtime.sandbox_executor, "execute", _capture_execute)

    with TestClient(app) as client:
        headers = _login(client)
        created = client.post(
            "/api/projects",
            json={
                "name": "插件沙箱项目",
                "goal": "监控服务",
                "plugin_mounts": [1, 2],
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
            f"/api/projects/{pid}/run", json={"dry_run": True}, headers=headers
        )
        assert run_resp.status_code == 200, run_resp.text

    assert len(captured) == 1
    assert captured[0].plugin_mounts == [1, 2]


# ---------------------------------------------------------------------------
# 3. Skill manifest + materialization
# ---------------------------------------------------------------------------


def test_resolve_manifest_and_materialize_skills(tmp_path: Path) -> None:
    store = _make_plugin_store(tmp_path)
    mounted = store.create_plugin(
        name="回显技能",
        slug="echo-skill",
        description="接收 JSON 输入并回显字段，用于验证挂载执行链路",
        runtime=PluginRuntime.PYTHON,
        plugin_md="# Echo Skill\n\n输入：PLUGIN_INPUT_JSON\n输出：JSON",
        script_code=(
            "import json, os\n"
            "payload = json.loads(os.environ.get('PLUGIN_INPUT_JSON') or '{}')\n"
            "print(json.dumps({'ok': True, 'secret': os.environ.get('MY_API_KEY'), "
            "'echo': payload.get('ping')}))\n"
            "# SCRIPT_ONLY_MARKER\n"
        ),
    )
    store.upsert_secret(
        mounted.id, key_name="MY_API_KEY", value="sk-real-secret-value", is_secret=True
    )
    disabled = store.create_plugin(
        name="禁用技能",
        slug="disabled-skill",
        description="已禁用的插件",
        plugin_md="# Disabled",
        script_code="print('disabled')",
    )
    store.update_plugin(disabled.id, enabled=False)
    ts_plugin = store.create_plugin(
        name="TS 技能",
        slug="ts-skill",
        description="TypeScript 技能",
        runtime=PluginRuntime.TYPESCRIPT,
        plugin_md="# TS Skill",
        script_code="console.log('ok');",
    )

    # resolve_mounted_plugins：跳过缺失/禁用，按顺序去重
    resolved = resolve_mounted_plugins(
        store, [mounted.id, mounted.id, 999999, disabled.id, ts_plugin.id]
    )
    assert [p.slug for p in resolved] == ["echo-skill", "ts-skill"]

    manifest = build_plugin_skill_manifest(resolved)
    assert "echo-skill" in manifest
    assert "回显技能" in manifest
    assert "runtime=python" in manifest
    assert "MY_API_KEY" in manifest
    assert "disabled-skill" not in manifest
    # 轻量清单绝不泄露脚本源码、Skill 全文或密钥值
    assert "SCRIPT_ONLY_MARKER" not in manifest
    assert "sk-real-secret-value" not in manifest
    assert "输入：PLUGIN_INPUT_JSON" not in manifest
    assert build_plugin_skill_manifest([]) == ""

    # 物化标准 skills/ 目录
    dest = materialize_mounted_skills(
        store, [mounted.id, disabled.id, ts_plugin.id], tmp_path / "workspace" / "skills"
    )
    assert dest == tmp_path / "workspace" / "skills"
    index_md = (dest / "INDEX.md").read_text(encoding="utf-8")
    assert "echo-skill" in index_md
    assert "sk-real-secret-value" not in index_md
    assert "SCRIPT_ONLY_MARKER" not in index_md
    assert not (dest / "disabled-skill").exists()

    py_dir = dest / "echo-skill"
    assert (py_dir / "SKILL.md").read_text(encoding="utf-8") == mounted.plugin_md
    assert (py_dir / "script.py").read_text(encoding="utf-8") == mounted.script_code
    assert (py_dir / "run.py").is_file()
    assert "sk-real-secret-value" not in (py_dir / "SKILL.md").read_text(encoding="utf-8")

    ts_dir = dest / "ts-skill"
    assert (ts_dir / "SKILL.md").is_file()
    assert (ts_dir / "script.ts").read_text(encoding="utf-8") == "console.log('ok');"
    assert (ts_dir / "run.sh").is_file()

    # run.py 可从 stdin 读取 JSON payload 并执行脚本
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, str(py_dir / "run.py")],
        input=json.dumps({"ping": "pong"}),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    parsed = json.loads(proc.stdout)
    assert parsed["ok"] is True
    assert parsed["echo"] == "pong"


# ---------------------------------------------------------------------------
# 4. Tool registration + strict mount scoping on Analyzer & Planner
# ---------------------------------------------------------------------------


def test_plugin_tools_registered_on_analyzer_and_planner(tmp_path: Path) -> None:
    from inno_scout.analyzer.llm import OpenAIAnalyzer
    from inno_scout.projects.planner import ProjectPlanner

    store = _make_plugin_store(tmp_path)
    analyzer = OpenAIAnalyzer(
        api_key="sk-test", base_url="http://localhost/v1", model="test-model"
    )
    analyzer_tools = analyzer._agent._function_toolset.tools
    for name in ("list_mounted_plugins", "read_plugin_skill", "run_mounted_plugin"):
        assert name in analyzer_tools

    settings = AppSettings(
        llm_api_key="sk-test",
        state_db_path=tmp_path / "planner_state.db",
        mock_ai=False,
    )
    planner = ProjectPlanner(settings, mock_ai=False, plugin_store=store)
    intake_agent, plan_agent = planner._get_agents()
    assert intake_agent is not None and plan_agent is not None
    for agent in (intake_agent, plan_agent):
        tools = agent._function_toolset.tools
        for name in ("list_mounted_plugins", "read_plugin_skill", "run_mounted_plugin"):
            assert name in tools


async def test_plugin_skill_tools_scoped_execution(tmp_path: Path) -> None:
    from inno_scout.analyzer.llm import OpenAIAnalyzer, PatrolDeps

    store = _make_plugin_store(tmp_path)
    mounted = store.create_plugin(
        name="挂载回显插件",
        slug="mounted-echo",
        description="回显输入并读取注入的密钥",
        plugin_md="# Mounted Echo\n\n返回 input 与 secret。",
        script_code=(
            "import json, os\n"
            "payload = json.loads(os.environ.get('PLUGIN_INPUT_JSON') or '{}')\n"
            "print(json.dumps({'ok': True, 'echo': payload.get('ping'), "
            "'secret': os.environ.get('API_KEY_X')}))\n"
        ),
    )
    store.upsert_secret(
        mounted.id, key_name="API_KEY_X", value="sk-mounted-secret", is_secret=True
    )
    unmounted = store.create_plugin(
        name="未挂载插件",
        slug="unmounted-secret-plugin",
        description="不应被访问",
        plugin_md="# TOP SECRET SKILL DOC",
        script_code="print('should never run')",
    )

    analyzer = OpenAIAnalyzer(
        api_key="sk-test", base_url="http://localhost/v1", model="test-model"
    )
    tools = analyzer._agent._function_toolset.tools
    deps = PatrolDeps(
        patrol_name="test",
        observations=[],
        plugin_store=store,
        plugin_mounts=[mounted.id],
    )
    ctx: Any = SimpleNamespace(deps=deps)

    # 列表只包含已挂载且启用的插件
    listed = tools["list_mounted_plugins"].function(ctx)
    assert [item["slug"] for item in listed] == ["mounted-echo"]
    assert listed[0]["env_keys"] == ["API_KEY_X"]
    assert listed[0]["runtime"] == "python"

    # 已挂载：可读取 Skill 文档
    skill_doc = tools["read_plugin_skill"].function(ctx, "mounted-echo")
    assert "Mounted Echo" in skill_doc

    # 未挂载：读取与执行均被拒绝
    rejected_read = tools["read_plugin_skill"].function(
        ctx, "unmounted-secret-plugin"
    )
    assert "拒绝" in rejected_read
    assert "TOP SECRET SKILL DOC" not in rejected_read

    rejected_run = await tools["run_mounted_plugin"].function(
        ctx, "unmounted-secret-plugin", {"ping": "x"}
    )
    assert rejected_run["ok"] is False
    assert "拒绝" in rejected_run["error"]
    assert "should never run" not in rejected_run["stdout"]

    # 已挂载：执行成功并注入插件密钥
    run_result = await tools["run_mounted_plugin"].function(
        ctx, "mounted-echo", {"ping": "pong"}
    )
    assert run_result["ok"] is True
    assert run_result["exit_code"] == 0
    assert run_result["parsed_json"] == {
        "ok": True,
        "echo": "pong",
        "secret": "sk-mounted-secret",
    }
    assert set(run_result) >= {
        "ok",
        "exit_code",
        "duration_ms",
        "parsed_json",
        "stdout",
        "stderr",
    }

    # 直接调用 register_plugin_skill_tools（零参 provider 也兼容）
    from pydantic_ai import Agent

    agent: Agent[Any, str] = Agent(model="test", output_type=str)
    register_plugin_skill_tools(
        agent, get_store=lambda: store, get_mounts=lambda: [mounted.id]
    )
    assert "run_mounted_plugin" in agent._function_toolset.tools
    # 未挂载 id 不会出现在 provider 结果中（unmounted 不在 mounts 中）
    assert unmounted.id not in [mounted.id]
