from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """从环境变量 / .env 加载运行时密钥与全局配置。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OpenAI-compatible LLM settings
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 45.0

    # Notifiers
    feishu_webhook_url: str = ""
    feishu_webhook_secret: str = ""
    generic_webhook_url: str = ""
    generic_webhook_token: str = ""

    # Runtime & State
    state_db_path: Path = Path(".data/scout_state.db")
    alert_cooldown_minutes: int = 60
    patrol_interval_minutes: int = 15
    mock_ai: bool = False
    dry_run: bool = False
    # Auth & Security
    internal_api_token: str = ""
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    admin_username: str = "admin"
    admin_password: str = "admin123456"
    session_ttl_hours: int = 168
    totp_issuer: str = "inno-scout"
    log_level: str = "INFO"

    # Contract review (合同审查智能体)
    contract_webhook_token: str = ""
    contract_engine_timeout_seconds: float = 600.0
    contract_codex_model: str = ""
    contract_claude_model: str = ""
    contract_max_upload_mb: int = 20

    # 合同审查沙箱排队与并发（X = 最大并发沙箱数）
    contract_max_concurrent: int = 2
    contract_sandbox_mode: str = "auto"  # auto | docker | process
    contract_sandbox_volume: str = ""  # 共享卷名（docker 模式）；留空则自动探测 /app/data 挂载卷
    contract_sandbox_image: str = ""  # 默认 inno-scout:latest
    contract_sandbox_memory: str = ""
    contract_sandbox_cpus: str = ""
    contract_sandbox_timeout_seconds: float = 900.0


class HealthCheckConfig(BaseModel):
    enabled: bool = True
    path: str = "/health"
    expected_status: list[int] = Field(default_factory=lambda: [200])
    latency_warn_ms: int | None = None
    expected_body_contains: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)


class SecurityCheckConfig(BaseModel):
    enabled: bool = True
    check_tls: bool = True
    check_headers: bool = True
    cert_warn_days: int | None = None
    sensitive_paths: list[str] = Field(default_factory=list)
    required_headers: list[str] = Field(
        default_factory=lambda: [
            "strict-transport-security",
            "x-content-type-options",
            "x-frame-options",
        ]
    )


class ServiceTarget(BaseModel):
    name: str
    owner: str = "unassigned"
    base_url: str
    timeout_seconds: float | None = None
    health: HealthCheckConfig = Field(default_factory=HealthCheckConfig)
    security: SecurityCheckConfig = Field(default_factory=SecurityCheckConfig)


class PatrolDefaults(BaseModel):
    timeout_seconds: float = 10.0
    latency_warn_ms: int = 1500
    cert_warn_days: int = 14
    cooldown_minutes: int = 60


class PatrolConfig(BaseModel):
    patrol_name: str = "default-patrol"
    defaults: PatrolDefaults = Field(default_factory=PatrolDefaults)
    services: list[ServiceTarget] = Field(default_factory=list)


def load_patrol_config(path: Path) -> PatrolConfig:
    if not path.exists():
        raise FileNotFoundError(f"Patrol config file not found: {path}")
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return PatrolConfig.model_validate(raw)
