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
) -> CodexEngine | ClaudeCodeEngine:
    if kind == EngineKind.CODEX.value:
        return CodexEngine(model=model, timeout_seconds=timeout_seconds)
    if kind == EngineKind.CLAUDE_CODE.value:
        return ClaudeCodeEngine(model=model, timeout_seconds=timeout_seconds)
    raise ValueError(f"unsupported CLI engine kind: {kind}")
