from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from inno_scout.config import AppSettings
from inno_scout.plugins.store import decrypt_secret, encrypt_secret, mask_secret

DEFAULT_MASTER_SECRET = "inno-scout-default-master-key"
_WIRE_APIS = ("responses", "chat")


class ModelConfig(BaseModel):
    """统一的模型配置（解耦 OpenAI 兼容端点与 Anthropic 兼容端点）。"""

    openai_base_url: str = ""
    openai_api_key: str = ""
    openai_model: str = ""
    codex_wire_api: Literal["responses", "chat"] = "responses"
    anthropic_base_url: str = ""
    anthropic_auth_token: str = ""
    anthropic_model: str = ""
    reuse_openai_key_for_anthropic: bool = True
    updated_at: str = ""

    @property
    def effective_anthropic_token(self) -> str:
        if self.anthropic_auth_token.strip():
            return self.anthropic_auth_token.strip()
        if self.reuse_openai_key_for_anthropic:
            return self.openai_api_key.strip()
        return ""

    @property
    def effective_anthropic_model(self) -> str:
        if self.anthropic_model.strip():
            return self.anthropic_model.strip()
        return self.openai_model.strip()


class ModelConfigUpdate(BaseModel):
    """部分更新：未提供（None）或空密钥时保留已有值，除非显式 clear_*。"""

    openai_base_url: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = None
    codex_wire_api: Literal["responses", "chat"] | None = None
    anthropic_base_url: str | None = None
    anthropic_auth_token: str | None = None
    anthropic_model: str | None = None
    reuse_openai_key_for_anthropic: bool | None = None
    clear_openai_api_key: bool = False
    clear_anthropic_auth_token: bool = False


class EngineEffectivePreview(BaseModel):
    base_url: str = ""
    model: str = ""
    configured: bool = False
    wire_api: str = ""


class ModelConfigPublic(BaseModel):
    """返回给前端的配置视图：密钥永不回传明文，仅返回是否已配置与脱敏值。"""

    openai_base_url: str = ""
    openai_model: str = ""
    codex_wire_api: str = "responses"
    has_openai_api_key: bool = False
    masked_openai_api_key: str = ""
    anthropic_base_url: str = ""
    anthropic_model: str = ""
    reuse_openai_key_for_anthropic: bool = True
    has_anthropic_auth_token: bool = False
    masked_anthropic_auth_token: str = ""
    effective_builtin: EngineEffectivePreview = EngineEffectivePreview()
    effective_codex: EngineEffectivePreview = EngineEffectivePreview()
    effective_claude_code: EngineEffectivePreview = EngineEffectivePreview()
    updated_at: str = ""


def _master_secret(settings: AppSettings) -> str:
    return settings.internal_api_token or settings.admin_password or DEFAULT_MASTER_SECRET


def _preview(
    *,
    base_url: str,
    model: str,
    configured: bool,
    wire_api: str = "",
) -> EngineEffectivePreview:
    return EngineEffectivePreview(
        base_url=base_url,
        model=model,
        configured=configured,
        wire_api=wire_api,
    )


class ModelConfigStore:
    """SQLite 持久化的统一模型配置（API Key / Auth Token 认证加密存储）。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_model_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    # --- persistence ---

    def _load_db_config(self, settings: AppSettings) -> ModelConfig | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT config_json, updated_at FROM app_model_config WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(str(row["config_json"] or "{}"))
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        secret = _master_secret(settings)
        openai_key = ""
        anthro_token = ""
        if data.get("openai_api_key_enc"):
            try:
                openai_key = decrypt_secret(str(data["openai_api_key_enc"]), secret)
            except ValueError:
                openai_key = ""
        if data.get("anthropic_auth_token_enc"):
            try:
                anthro_token = decrypt_secret(str(data["anthropic_auth_token_enc"]), secret)
            except ValueError:
                anthro_token = ""
        wire_api = str(data.get("codex_wire_api") or "responses")
        if wire_api not in _WIRE_APIS:
            wire_api = "responses"
        return ModelConfig(
            openai_base_url=str(data.get("openai_base_url") or ""),
            openai_api_key=openai_key,
            openai_model=str(data.get("openai_model") or ""),
            codex_wire_api=wire_api,  # type: ignore[arg-type]
            anthropic_base_url=str(data.get("anthropic_base_url") or ""),
            anthropic_auth_token=anthro_token,
            anthropic_model=str(data.get("anthropic_model") or ""),
            reuse_openai_key_for_anthropic=bool(data.get("reuse_openai_key_for_anthropic", True)),
            updated_at=str(row["updated_at"] or ""),
        )

    def _write_db_config(self, cfg: ModelConfig, settings: AppSettings) -> None:
        secret = _master_secret(settings)
        payload: dict[str, Any] = {
            "openai_base_url": cfg.openai_base_url,
            "openai_api_key_enc": (
                encrypt_secret(cfg.openai_api_key, secret) if cfg.openai_api_key else ""
            ),
            "openai_model": cfg.openai_model,
            "codex_wire_api": cfg.codex_wire_api,
            "anthropic_base_url": cfg.anthropic_base_url,
            "anthropic_auth_token_enc": (
                encrypt_secret(cfg.anthropic_auth_token, secret) if cfg.anthropic_auth_token else ""
            ),
            "anthropic_model": cfg.anthropic_model,
            "reuse_openai_key_for_anthropic": cfg.reuse_openai_key_for_anthropic,
        }
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_model_config (id, config_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(payload, ensure_ascii=False), now),
            )

    # --- resolution ---

    def resolve(self, settings: AppSettings) -> ModelConfig:
        """加载 DB 覆盖项，未设置字段回退到 .env / 环境变量默认值。"""
        db_cfg = self._load_db_config(settings)
        env = os.environ
        db = db_cfg or ModelConfig()

        def pick(db_value: str, *fallbacks: str) -> str:
            clean = db_value.strip()
            if clean:
                return clean
            for fb in fallbacks:
                if fb and fb.strip():
                    return fb.strip()
            return ""

        return ModelConfig(
            openai_base_url=pick(db.openai_base_url, settings.llm_base_url),
            openai_api_key=pick(db.openai_api_key, settings.llm_api_key),
            openai_model=pick(
                db.openai_model,
                settings.llm_model,
                settings.codex_model,
            ),
            codex_wire_api=db.codex_wire_api if db_cfg is not None else "responses",
            anthropic_base_url=pick(
                db.anthropic_base_url,
                env.get("ANTHROPIC_BASE_URL", ""),
            ),
            anthropic_auth_token=pick(
                db.anthropic_auth_token,
                env.get("ANTHROPIC_AUTH_TOKEN", ""),
            ),
            anthropic_model=pick(
                db.anthropic_model,
                env.get("ANTHROPIC_MODEL", ""),
                settings.claude_model,
            ),
            reuse_openai_key_for_anthropic=db.reuse_openai_key_for_anthropic,
            updated_at=db.updated_at,
        )

    def save(self, update: ModelConfigUpdate, settings: AppSettings) -> ModelConfigPublic:
        """合并已有 DB 记录与本次更新（空密钥保留旧值，clear_* 显式清空）并落盘。"""
        existing = self._load_db_config(settings) or ModelConfig()

        def merge_text(current: str, incoming: str | None) -> str:
            if incoming is None:
                return current
            return incoming.strip()

        openai_key = existing.openai_api_key
        if update.clear_openai_api_key:
            openai_key = ""
        elif update.openai_api_key is not None and update.openai_api_key.strip():
            openai_key = update.openai_api_key.strip()

        anthro_token = existing.anthropic_auth_token
        if update.clear_anthropic_auth_token:
            anthro_token = ""
        elif update.anthropic_auth_token is not None and update.anthropic_auth_token.strip():
            anthro_token = update.anthropic_auth_token.strip()

        merged = ModelConfig(
            openai_base_url=merge_text(existing.openai_base_url, update.openai_base_url),
            openai_api_key=openai_key,
            openai_model=merge_text(existing.openai_model, update.openai_model),
            codex_wire_api=update.codex_wire_api or existing.codex_wire_api,
            anthropic_base_url=merge_text(existing.anthropic_base_url, update.anthropic_base_url),
            anthropic_auth_token=anthro_token,
            anthropic_model=merge_text(existing.anthropic_model, update.anthropic_model),
            reuse_openai_key_for_anthropic=(
                update.reuse_openai_key_for_anthropic
                if update.reuse_openai_key_for_anthropic is not None
                else existing.reuse_openai_key_for_anthropic
            ),
        )
        self._write_db_config(merged, settings)
        return self.to_public(self.resolve(settings))

    def apply_to_settings(
        self,
        settings: AppSettings,
        cfg: ModelConfig | None = None,
    ) -> AppSettings:
        """把统一模型配置映射回 AppSettings（builtin / codex / claude_code 共用）。"""
        resolved = cfg or self.resolve(settings)
        return settings.model_copy(
            update={
                "llm_base_url": resolved.openai_base_url,
                "llm_api_key": resolved.openai_api_key,
                "llm_model": resolved.openai_model,
                "codex_model": resolved.openai_model,
                "claude_model": resolved.effective_anthropic_model,
            }
        )

    def to_public(self, cfg: ModelConfig) -> ModelConfigPublic:
        openai_key = cfg.openai_api_key.strip()
        anthro_token = cfg.anthropic_auth_token.strip()
        effective_token = cfg.effective_anthropic_token
        effective_model = cfg.effective_anthropic_model
        openai_configured = bool(
            cfg.openai_base_url.strip() and cfg.openai_model.strip() and openai_key
        )
        claude_configured = bool(
            effective_model and (effective_token or cfg.anthropic_base_url.strip())
        )
        return ModelConfigPublic(
            openai_base_url=cfg.openai_base_url,
            openai_model=cfg.openai_model,
            codex_wire_api=cfg.codex_wire_api,
            has_openai_api_key=bool(openai_key),
            masked_openai_api_key=mask_secret(openai_key) if openai_key else "",
            anthropic_base_url=cfg.anthropic_base_url,
            anthropic_model=cfg.anthropic_model,
            reuse_openai_key_for_anthropic=cfg.reuse_openai_key_for_anthropic,
            has_anthropic_auth_token=bool(anthro_token),
            masked_anthropic_auth_token=mask_secret(anthro_token) if anthro_token else "",
            effective_builtin=_preview(
                base_url=cfg.openai_base_url,
                model=cfg.openai_model,
                configured=openai_configured,
            ),
            effective_codex=_preview(
                base_url=cfg.openai_base_url,
                model=cfg.openai_model,
                configured=openai_configured,
                wire_api=cfg.codex_wire_api,
            ),
            effective_claude_code=_preview(
                base_url=cfg.anthropic_base_url,
                model=effective_model,
                configured=claude_configured,
            ),
            updated_at=cfg.updated_at,
        )
