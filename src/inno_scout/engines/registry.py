from __future__ import annotations

from inno_scout.engines.claude_code import ClaudeCodeEngine
from inno_scout.engines.codex import CodexEngine
from inno_scout.engines.models import EngineKind

CLI_ENGINE_KINDS: tuple[str, ...] = (EngineKind.CODEX.value, EngineKind.CLAUDE_CODE.value)


def create_cli_engine(
    kind: str,
    *,
    model: str = "",
    timeout_seconds: float = 600.0,
    base_url: str = "",
    api_key: str = "",
    wire_api: str = "responses",
) -> CodexEngine | ClaudeCodeEngine:
    if kind == EngineKind.CODEX.value:
        return CodexEngine(
            model=model,
            timeout_seconds=timeout_seconds,
            base_url=base_url,
            api_key=api_key,
            wire_api=wire_api,
        )
    if kind == EngineKind.CLAUDE_CODE.value:
        return ClaudeCodeEngine(
            model=model,
            timeout_seconds=timeout_seconds,
            base_url=base_url,
            auth_token=api_key,
        )
    raise ValueError(f"unsupported CLI engine kind: {kind}")
