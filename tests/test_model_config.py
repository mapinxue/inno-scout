from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from inno_scout.ai import ModelConfigStore, ModelConfigUpdate
from inno_scout.config import AppSettings
from inno_scout.engines import ClaudeCodeEngine, CodexEngine, create_cli_engine


def _settings(tmp_path: Path, **overrides: Any) -> AppSettings:
    base: dict[str, Any] = {
        "state_db_path": tmp_path / "scout_state.db",
        "internal_api_token": "",
        "admin_password": "test-master-password",
        "llm_base_url": "https://env.example/v1",
        "llm_api_key": "sk-env-fallback-key",
        "llm_model": "env-model",
        "codex_model": "",
        "claude_model": "",
    }
    base.update(overrides)
    return AppSettings(**base)


@pytest.fixture(autouse=True)
def _clean_anthropic_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL"):
        monkeypatch.delenv(key, raising=False)


# ---------------------------------------------------------------------------
# Encryption at rest
# ---------------------------------------------------------------------------


def test_secrets_encrypted_at_rest(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = ModelConfigStore(settings.state_db_path)
    plain_openai = "sk-openai-plaintext-secret-123456"
    plain_anthropic = "ant-auth-plaintext-secret-654321"
    store.save(
        ModelConfigUpdate(
            openai_base_url="https://gw.example/v1",
            openai_model="gpt-x",
            openai_api_key=plain_openai,
            anthropic_base_url="https://anthro.example",
            anthropic_model="claude-x",
            anthropic_auth_token=plain_anthropic,
        ),
        settings,
    )

    raw_bytes = settings.state_db_path.read_bytes()
    raw_text = raw_bytes.decode("utf-8", errors="ignore")
    assert plain_openai not in raw_text
    assert plain_anthropic not in raw_text

    with sqlite3.connect(settings.state_db_path) as conn:
        row = conn.execute("SELECT config_json FROM app_model_config WHERE id = 1").fetchone()
    assert row is not None
    config_json = str(row[0])
    assert plain_openai not in config_json
    assert plain_anthropic not in config_json

    resolved = store.resolve(settings)
    assert resolved.openai_api_key == plain_openai
    assert resolved.anthropic_auth_token == plain_anthropic


# ---------------------------------------------------------------------------
# resolve / save semantics
# ---------------------------------------------------------------------------


def test_resolve_falls_back_to_settings(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = ModelConfigStore(settings.state_db_path)
    resolved = store.resolve(settings)
    assert resolved.openai_base_url == "https://env.example/v1"
    assert resolved.openai_api_key == "sk-env-fallback-key"
    assert resolved.openai_model == "env-model"
    assert resolved.codex_wire_api == "responses"
    assert resolved.reuse_openai_key_for_anthropic is True
    assert resolved.effective_anthropic_token == "sk-env-fallback-key"
    assert resolved.effective_anthropic_model == "env-model"


def test_resolve_anthropic_env_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://anthro.env")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "env-anthro-token")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-env-model")
    settings = _settings(tmp_path)
    store = ModelConfigStore(settings.state_db_path)
    resolved = store.resolve(settings)
    assert resolved.anthropic_base_url == "https://anthro.env"
    assert resolved.anthropic_auth_token == "env-anthro-token"
    assert resolved.anthropic_model == "claude-env-model"
    assert resolved.effective_anthropic_token == "env-anthro-token"
    assert resolved.effective_anthropic_model == "claude-env-model"


def test_save_preserves_secret_on_partial_update_and_clears(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = ModelConfigStore(settings.state_db_path)
    first = store.save(
        ModelConfigUpdate(
            openai_api_key="sk-first-secret-abcdef",
            openai_model="gpt-first",
        ),
        settings,
    )
    assert first.has_openai_api_key is True
    assert first.masked_openai_api_key != "sk-first-secret-abcdef"
    assert first.masked_openai_api_key.startswith("sk-")
    assert first.masked_openai_api_key.endswith("def")

    # 部分更新：省略 / 空字符串的密钥保留旧值
    second = store.save(
        ModelConfigUpdate(openai_api_key="", openai_model="gpt-second"),
        settings,
    )
    assert second.openai_model == "gpt-second"
    assert second.has_openai_api_key is True
    assert store.resolve(settings).openai_api_key == "sk-first-secret-abcdef"

    # 显式清空密钥 -> 回退到 settings 中的环境密钥
    third = store.save(ModelConfigUpdate(clear_openai_api_key=True), settings)
    assert store.resolve(settings).openai_api_key == "sk-env-fallback-key"
    assert third.has_openai_api_key is True

    # 环境无密钥时清空即为未配置
    empty_settings = _settings(tmp_path / "empty", llm_api_key="")
    empty_store = ModelConfigStore(empty_settings.state_db_path)
    empty_store.save(ModelConfigUpdate(openai_api_key="sk-temp"), empty_settings)
    cleared = empty_store.save(
        ModelConfigUpdate(clear_openai_api_key=True), empty_settings
    )
    assert cleared.has_openai_api_key is False
    assert cleared.masked_openai_api_key == ""
    assert empty_store.resolve(empty_settings).openai_api_key == ""


def test_reuse_openai_key_for_anthropic(tmp_path: Path) -> None:
    settings = _settings(tmp_path, llm_api_key="")
    store = ModelConfigStore(settings.state_db_path)
    store.save(
        ModelConfigUpdate(
            openai_api_key="sk-shared-key-999999",
            anthropic_model="claude-sonnet",
            reuse_openai_key_for_anthropic=True,
        ),
        settings,
    )
    cfg = store.resolve(settings)
    assert cfg.anthropic_auth_token == ""
    assert cfg.effective_anthropic_token == "sk-shared-key-999999"
    assert cfg.effective_anthropic_model == "claude-sonnet"

    store.save(ModelConfigUpdate(reuse_openai_key_for_anthropic=False), settings)
    cfg = store.resolve(settings)
    assert cfg.effective_anthropic_token == ""

    # 显式 Anthropic Token 优先于复用
    store.save(
        ModelConfigUpdate(
            reuse_openai_key_for_anthropic=True,
            anthropic_auth_token="ant-explicit-token-111111",
        ),
        settings,
    )
    cfg = store.resolve(settings)
    assert cfg.effective_anthropic_token == "ant-explicit-token-111111"


def test_apply_to_settings(tmp_path: Path) -> None:
    settings = _settings(tmp_path, llm_api_key="")
    store = ModelConfigStore(settings.state_db_path)
    store.save(
        ModelConfigUpdate(
            openai_base_url="https://gw.example/v1",
            openai_api_key="sk-applied-12345678",
            openai_model="gpt-applied",
            anthropic_base_url="https://anthro.example",
            anthropic_auth_token="ant-applied-12345678",
            anthropic_model="claude-applied",
            codex_wire_api="chat",
        ),
        settings,
    )
    effective = store.apply_to_settings(settings)
    assert effective.llm_base_url == "https://gw.example/v1"
    assert effective.llm_api_key == "sk-applied-12345678"
    assert effective.llm_model == "gpt-applied"
    assert effective.codex_model == "gpt-applied"
    assert effective.claude_model == "claude-applied"

    # 未显式配置 anthropic model 时回退到 openai model
    store.save(ModelConfigUpdate(anthropic_model=""), settings)
    effective = store.apply_to_settings(settings)
    assert effective.claude_model == "gpt-applied"


# ---------------------------------------------------------------------------
# CLI engine command / env generation
# ---------------------------------------------------------------------------


def test_codex_engine_custom_base_url_command_and_env(tmp_path: Path) -> None:
    engine = CodexEngine(
        model="gpt-codex-x",
        base_url="https://gw.example/v1",
        api_key="sk-codex-secret",
        wire_api="chat",
    )
    cmd = engine.build_command(
        workdir=tmp_path,
        schema_path=tmp_path / "schema.json",
        last_message_path=tmp_path / "last.json",
        prompt="hello",
    )
    assert "-c" in cmd
    assert "model_provider=inno_custom" in cmd
    assert "model_providers.inno_custom.name=inno_custom" in cmd
    assert "model_providers.inno_custom.base_url=https://gw.example/v1" in cmd
    assert "model_providers.inno_custom.env_key=OPENAI_API_KEY" in cmd
    assert "model_providers.inno_custom.wire_api=chat" in cmd
    assert cmd[cmd.index("-m") + 1] == "gpt-codex-x"
    assert cmd[-1] == "hello"

    extra = engine.build_extra_env()
    assert extra["OPENAI_API_KEY"] == "sk-codex-secret"
    assert extra["OPENAI_BASE_URL"] == "https://gw.example/v1"

    # 未提供 base_url 时不追加自定义 provider 配置
    plain = CodexEngine(model="m")
    plain_cmd = plain.build_command(
        workdir=tmp_path,
        schema_path=tmp_path / "schema.json",
        last_message_path=tmp_path / "last.json",
        prompt="hi",
    )
    assert "model_provider=inno_custom" not in plain_cmd
    assert plain.build_extra_env() == {}


def test_claude_code_engine_env_and_command(tmp_path: Path) -> None:
    engine = ClaudeCodeEngine(
        model="claude-custom-model",
        base_url="https://anthro.example",
        auth_token="ant-token-secret",
    )
    extra = engine.build_extra_env()
    assert extra["ANTHROPIC_BASE_URL"] == "https://anthro.example"
    assert extra["ANTHROPIC_AUTH_TOKEN"] == "ant-token-secret"
    assert extra["ANTHROPIC_API_KEY"] == "ant-token-secret"
    assert extra["ANTHROPIC_MODEL"] == "claude-custom-model"
    assert extra["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "claude-custom-model"
    assert extra["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "claude-custom-model"
    assert extra["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "claude-custom-model"
    assert extra["CLAUDE_CODE_SUBAGENT_MODEL"] == "claude-custom-model"

    cmd = engine.build_command(prompt="p", output_schema={"type": "object"})
    assert cmd[cmd.index("--model") + 1] == "claude-custom-model"

    # 仅配置 base_url 时不写入模型相关环境变量
    bare = ClaudeCodeEngine(base_url="https://anthro.example")
    assert bare.build_extra_env() == {"ANTHROPIC_BASE_URL": "https://anthro.example"}


def test_create_cli_engine_forwards_model_config() -> None:
    codex = create_cli_engine(
        "codex",
        model="gpt-1",
        base_url="https://gw.example/v1",
        api_key="sk-key",
        wire_api="chat",
    )
    assert isinstance(codex, CodexEngine)
    assert codex.base_url == "https://gw.example/v1"
    assert codex.api_key == "sk-key"
    assert codex.wire_api == "chat"
    assert codex.model == "gpt-1"

    claude = create_cli_engine(
        "claude_code",
        model="claude-1",
        base_url="https://anthro.example",
        api_key="ant-key",
    )
    assert isinstance(claude, ClaudeCodeEngine)
    assert claude.base_url == "https://anthro.example"
    assert claude.auth_token == "ant-key"
    assert claude.model == "claude-1"


# ---------------------------------------------------------------------------
# Web API: GET / PUT /api/settings/model
# ---------------------------------------------------------------------------


def _make_app(tmp_path: Path) -> Any:
    from inno_scout.web import create_app

    settings = _settings(tmp_path)
    return create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )


def _login(client: Any) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "test-master-password"},
    )
    assert resp.status_code == 200
    return {"X-Session-Token": resp.json()["session_token"]}


def test_model_config_api_get_put(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/settings/model").status_code == 401
        headers = _login(client)

        initial = client.get("/api/settings/model", headers=headers)
        assert initial.status_code == 200
        data = initial.json()
        assert data["openai_base_url"] == "https://env.example/v1"
        assert data["openai_model"] == "env-model"
        assert data["codex_wire_api"] == "responses"
        assert data["has_openai_api_key"] is True
        assert data["masked_openai_api_key"] != "sk-env-fallback-key"
        assert data["effective_builtin"]["configured"] is True
        assert data["effective_builtin"]["model"] == "env-model"
        assert data["effective_codex"]["wire_api"] == "responses"
        assert data["effective_claude_code"]["model"] == "env-model"

        updated = client.put(
            "/api/settings/model",
            json={
                "openai_base_url": "https://ui-gw.example/v1",
                "openai_api_key": "sk-ui-secret-key-123456",
                "openai_model": "gpt-ui-model",
                "codex_wire_api": "chat",
                "anthropic_base_url": "https://ui-anthro.example",
                "anthropic_auth_token": "ant-ui-secret-token-123456",
                "anthropic_model": "claude-ui-model",
                "reuse_openai_key_for_anthropic": True,
            },
            headers=headers,
        )
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert "sk-ui-secret-key-123456" not in updated.text
        assert "ant-ui-secret-token-123456" not in updated.text
        assert body["openai_base_url"] == "https://ui-gw.example/v1"
        assert body["openai_model"] == "gpt-ui-model"
        assert body["has_openai_api_key"] is True
        assert body["masked_openai_api_key"].startswith("sk-")
        assert body["masked_openai_api_key"].endswith("456")
        assert body["has_anthropic_auth_token"] is True
        assert body["masked_anthropic_auth_token"].startswith("ant")
        assert body["effective_builtin"] == {
            "base_url": "https://ui-gw.example/v1",
            "model": "gpt-ui-model",
            "configured": True,
            "wire_api": "",
        }
        assert body["effective_codex"] == {
            "base_url": "https://ui-gw.example/v1",
            "model": "gpt-ui-model",
            "configured": True,
            "wire_api": "chat",
        }
        assert body["effective_claude_code"] == {
            "base_url": "https://ui-anthro.example",
            "model": "claude-ui-model",
            "configured": True,
            "wire_api": "",
        }
        assert body["updated_at"]

        # 重启后（重新读取 DB）配置仍在，且部分更新不丢密钥
        fetched = client.get("/api/settings/model", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["openai_base_url"] == "https://ui-gw.example/v1"

        partial = client.put(
            "/api/settings/model",
            json={"openai_model": "gpt-ui-model-2"},
            headers=headers,
        )
        assert partial.status_code == 200
        partial_body = partial.json()
        assert partial_body["openai_model"] == "gpt-ui-model-2"
        assert partial_body["has_openai_api_key"] is True
        assert partial_body["has_anthropic_auth_token"] is True
        assert partial_body["effective_codex"]["model"] == "gpt-ui-model-2"

        # 清空密钥并关闭复用
        cleared = client.put(
            "/api/settings/model",
            json={
                "clear_openai_api_key": True,
                "clear_anthropic_auth_token": True,
                "reuse_openai_key_for_anthropic": False,
            },
            headers=headers,
        )
        assert cleared.status_code == 200
        cleared_body = cleared.json()
        # 回退到 settings 中的环境密钥（存在时 has 为 True）
        assert cleared_body["has_anthropic_auth_token"] is False
        assert cleared_body["reuse_openai_key_for_anthropic"] is False
        assert cleared_body["effective_claude_code"]["model"] == "claude-ui-model"
