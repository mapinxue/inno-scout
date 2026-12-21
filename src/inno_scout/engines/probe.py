from __future__ import annotations

import subprocess

from inno_scout.engines.models import EngineKind, EngineProbe


def _probe_binary(kind: str, binary: str | None) -> EngineProbe:
    if not binary:
        return EngineProbe(
            kind=kind,
            available=False,
            detail=f"未找到 {kind} CLI（检查 PATH 或 Docker 镜像是否安装）",
        )
    version = ""
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        text = (proc.stdout or proc.stderr).strip()
        if text:
            version = text.splitlines()[0][:200]
    except Exception as exc:  # noqa: BLE001
        return EngineProbe(kind=kind, available=False, binary=binary, detail=f"版本探测失败: {exc}")
    detail = "" if version else "CLI 存在但 --version 未输出版本号"
    return EngineProbe(kind=kind, available=True, binary=binary, version=version, detail=detail)


def probe_engine(kind: str) -> EngineProbe:
    """探测某个 CLI 引擎是否已安装可用（只查二进制与版本，不发模型请求）。"""
    if kind == EngineKind.CODEX.value:
        from inno_scout.engines.codex import CodexEngine

        return _probe_binary(kind, CodexEngine().resolve_binary())
    if kind == EngineKind.CLAUDE_CODE.value:
        from inno_scout.engines.claude_code import ClaudeCodeEngine

        return _probe_binary(kind, ClaudeCodeEngine().resolve_binary())
    return EngineProbe(kind=kind, available=False, detail="未知引擎")
