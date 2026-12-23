from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from inno_scout.engines.models import EngineKind, EngineRunResult
from inno_scout.engines.proc import run_cli_process


def _tail(text: str, limit: int = 600) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def _read_claude_settings() -> dict[str, Any]:
    """读取宿主 ~/.claude/settings.json（cc-switch 等工具写入的 env / model）。"""
    candidates: list[Path] = []
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or ""
    if home:
        candidates.append(Path(home) / ".claude" / "settings.json")
    with_home = Path.home() / ".claude" / "settings.json"
    if with_home not in candidates:
        candidates.append(with_home)
    for candidate in candidates:
        try:
            if candidate.is_file():
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            continue
    return {}


def parse_claude_output(stdout: str) -> dict[str, Any] | None:
    """解析 `claude -p --output-format json` 的单行 JSON 结果。"""
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        clean = line.strip()
        if clean.startswith("{"):
            try:
                parsed = json.loads(clean)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return None


class ClaudeCodeEngine:
    """Claude Code CLI（`claude -p`）无头适配器。

    - 使用 --bare 跳过 hooks / 插件 / MCP / keychain / CLAUDE.md 探测，避免拉起用户全局 MCP 卡住；
    - 凭据与网关：优先读取进程环境变量，其次读取 ~/.claude/settings.json 的 env 块（宿主 / cc-switch 配置）；
    - --bare 模式要求 ANTHROPIC_API_KEY，缺少时用 ANTHROPIC_AUTH_TOKEN 兜底（自定义网关场景）。
    """

    kind = EngineKind.CLAUDE_CODE

    def __init__(
        self,
        *,
        model: str = "",
        timeout_seconds: float = 600.0,
        base_url: str = "",
        auth_token: str = "",
    ) -> None:
        self.model = model.strip()
        self.timeout_seconds = timeout_seconds
        self.base_url = base_url.strip()
        self.auth_token = auth_token.strip()

    def resolve_binary(self) -> str | None:
        return shutil.which("claude")

    def build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        settings = _read_claude_settings()
        env_block = settings.get("env") or {}
        if isinstance(env_block, dict):
            for key, value in env_block.items():
                if isinstance(value, str) and key not in env:
                    env[key] = value
        if not env.get("ANTHROPIC_API_KEY") and env.get("ANTHROPIC_AUTH_TOKEN"):
            env["ANTHROPIC_API_KEY"] = env["ANTHROPIC_AUTH_TOKEN"]
        return env

    def build_extra_env(self) -> dict[str, str]:
        """UI 统一模型配置注入：网关 / 凭据 / 模型（含子代理默认模型）。"""
        extra: dict[str, str] = {}
        if self.base_url:
            extra["ANTHROPIC_BASE_URL"] = self.base_url
        if self.auth_token:
            extra["ANTHROPIC_AUTH_TOKEN"] = self.auth_token
            extra["ANTHROPIC_API_KEY"] = self.auth_token
        if self.model:
            extra["ANTHROPIC_MODEL"] = self.model
            extra["ANTHROPIC_DEFAULT_OPUS_MODEL"] = self.model
            extra["ANTHROPIC_DEFAULT_SONNET_MODEL"] = self.model
            extra["ANTHROPIC_DEFAULT_HAIKU_MODEL"] = self.model
            extra["CLAUDE_CODE_SUBAGENT_MODEL"] = self.model
        return extra

    def build_command(self, *, prompt: str, output_schema: dict[str, Any]) -> list[str]:
        binary = self.resolve_binary() or "claude"
        schema_json = json.dumps(output_schema, ensure_ascii=False, separators=(",", ":"))
        cmd = [
            binary,
            "-p",
            prompt,
            "--bare",
            "--output-format",
            "json",
            "--json-schema",
            schema_json,
        ]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def build_text_command(self, *, prompt: str) -> list[str]:
        """构造不带 `--json-schema` 的自由文本执行命令（用于 Markdown 蒸馏）。"""
        binary = self.resolve_binary() or "claude"
        cmd = [
            binary,
            "-p",
            prompt,
            "--bare",
            "--output-format",
            "json",
        ]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    async def run(
        self,
        *,
        prompt: str,
        workspace: Path,
        timeout_seconds: float | None = None,
    ) -> EngineRunResult:
        """自由文本模式：执行 prompt 并返回模型原始 Markdown 文本（`raw_text`）。"""
        binary = self.resolve_binary()
        if not binary:
            return EngineRunResult(
                kind=self.kind.value,
                ok=False,
                error="未找到 claude CLI：请安装 @anthropic-ai/claude-code（npm i -g @anthropic-ai/claude-code）并确认 PATH / 镜像内可用",
            )

        workdir = Path(workspace).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        effective_timeout = float(timeout_seconds or self.timeout_seconds)
        cmd = self.build_text_command(prompt=prompt)
        res = await run_cli_process(
            cmd,
            cwd=workdir,
            env=self.build_env(),
            extra_env=self.build_extra_env(),
            timeout_seconds=effective_timeout,
        )

        payload = parse_claude_output(res.stdout)
        error: str | None = None
        raw_text = ""
        session_id = ""
        usage: dict[str, Any] = {}
        cost_usd: float | None = None
        model = ""
        events: list[dict[str, Any]] = []

        if res.timed_out:
            error = f"claude -p 超时（>{effective_timeout:.0f}s），已终止进程树"
        elif payload is None:
            error = f"claude -p 未返回 JSON: {_tail(res.stdout) or _tail(res.stderr) or 'no output'}"
        else:
            raw_text = str(payload.get("result", "") or "").strip()
            session_id = str(payload.get("session_id", "") or "")
            raw_cost = payload.get("total_cost_usd")
            cost_usd = float(raw_cost) if isinstance(raw_cost, (int, float)) else None
            raw_usage = payload.get("usage")
            usage = raw_usage if isinstance(raw_usage, dict) else {}
            model_usage = payload.get("modelUsage")
            if isinstance(model_usage, dict) and model_usage:
                model = next(iter(model_usage.keys()))
            events.append(
                {
                    "type": str(payload.get("type", "result")),
                    "subtype": str(payload.get("subtype", "")),
                    "num_turns": payload.get("num_turns"),
                    "stop_reason": payload.get("stop_reason"),
                    "is_error": bool(payload.get("is_error")),
                }
            )
            if payload.get("is_error"):
                error = f"claude 返回错误: {_tail(raw_text) or _tail(res.stderr) or 'is_error=true'}"
            elif res.exit_code != 0:
                error = f"claude -p 退出码 {res.exit_code}: {_tail(res.stderr) or _tail(raw_text)}"
            elif not raw_text:
                error = "claude 未返回文本内容"

        return EngineRunResult(
            kind=self.kind.value,
            ok=error is None,
            exit_code=res.exit_code,
            raw_text=raw_text,
            final_message=raw_text,
            session_id=session_id,
            duration_ms=res.duration_ms,
            timed_out=res.timed_out,
            error=error,
            usage=usage,
            model=model,
            cost_usd=cost_usd,
            events=events,
            stderr_tail=_tail(res.stderr),
        )

    async def run_structured(
        self,
        *,
        prompt: str,
        workdir: Path,
        output_schema: dict[str, Any],
        timeout_seconds: float | None = None,
    ) -> EngineRunResult:
        binary = self.resolve_binary()
        if not binary:
            return EngineRunResult(
                kind=self.kind.value,
                ok=False,
                error="未找到 claude CLI：请安装 @anthropic-ai/claude-code（npm i -g @anthropic-ai/claude-code）并确认 PATH / 镜像内可用",
            )

        workdir = Path(workdir).resolve()
        effective_timeout = float(timeout_seconds or self.timeout_seconds)
        cmd = self.build_command(prompt=prompt, output_schema=output_schema)
        res = await run_cli_process(
            cmd,
            cwd=workdir,
            env=self.build_env(),
            extra_env=self.build_extra_env(),
            timeout_seconds=effective_timeout,
        )

        payload = parse_claude_output(res.stdout)
        error: str | None = None
        structured: dict[str, Any] | None = None
        final_message = ""
        session_id = ""
        usage: dict[str, Any] = {}
        cost_usd: float | None = None
        model = ""
        events: list[dict[str, Any]] = []

        if res.timed_out:
            error = f"claude -p 超时（>{effective_timeout:.0f}s），已终止进程树"
        elif payload is None:
            error = f"claude -p 未返回 JSON: {_tail(res.stdout) or _tail(res.stderr) or 'no output'}"
        else:
            final_message = str(payload.get("result", "") or "")
            session_id = str(payload.get("session_id", "") or "")
            raw_cost = payload.get("total_cost_usd")
            cost_usd = float(raw_cost) if isinstance(raw_cost, (int, float)) else None
            raw_usage = payload.get("usage")
            usage = raw_usage if isinstance(raw_usage, dict) else {}
            model_usage = payload.get("modelUsage")
            if isinstance(model_usage, dict) and model_usage:
                model = next(iter(model_usage.keys()))
            events.append(
                {
                    "type": str(payload.get("type", "result")),
                    "subtype": str(payload.get("subtype", "")),
                    "num_turns": payload.get("num_turns"),
                    "stop_reason": payload.get("stop_reason"),
                    "is_error": bool(payload.get("is_error")),
                }
            )
            if payload.get("is_error"):
                error = f"claude 返回错误: {_tail(final_message) or _tail(res.stderr) or 'is_error=true'}"
            elif res.exit_code != 0:
                error = f"claude -p 退出码 {res.exit_code}: {_tail(res.stderr) or _tail(final_message)}"
            else:
                so = payload.get("structured_output")
                if isinstance(so, dict):
                    structured = so
                elif final_message:
                    try:
                        parsed_msg = json.loads(final_message)
                        if isinstance(parsed_msg, dict):
                            structured = parsed_msg
                    except json.JSONDecodeError:
                        structured = None

        ok = error is None and structured is not None
        if error is None and not ok:
            error = "claude 未返回可解析的结构化 JSON（structured_output 缺失）"

        return EngineRunResult(
            kind=self.kind.value,
            ok=ok,
            exit_code=res.exit_code,
            structured=structured,
            final_message=final_message,
            session_id=session_id,
            duration_ms=res.duration_ms,
            timed_out=res.timed_out,
            error=error,
            usage=usage,
            model=model,
            cost_usd=cost_usd,
            events=events,
            stderr_tail=_tail(res.stderr),
        )
