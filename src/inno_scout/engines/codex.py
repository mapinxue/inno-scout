from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from inno_scout.engines.models import EngineKind, EngineRunResult
from inno_scout.engines.proc import run_cli_process

# 追加到 prompt 末尾的输出契约说明（不使用 --output-schema 时由它约束模型输出 JSON）
_JSON_OUTPUT_INSTRUCTION = (
    "\n\n【输出契约（必须严格遵守）】\n"
    "1. 最终答复只输出一个 JSON 对象，不要输出 Markdown 代码块标记（三个反引号），不要输出任何解释文字；\n"
    "2. 该 JSON 必须严格符合下面的 JSON Schema（字段名、类型、枚举值、必填项都不得改动）：\n"
)


def _tail(text: str, limit: int = 600) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def _extract_json(text: str) -> dict[str, Any] | None:
    """从模型最终文本里提取 JSON 对象（兼容 markdown 代码块与前后说明文字）。"""
    raw = (text or "").strip()
    if not raw:
        return None

    # 1) 直接解析
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2) 去掉 markdown 代码块围栏
    cleaned = raw
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 3) 截取最外层花括号之间的内容
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def parse_codex_jsonl(stdout: str) -> tuple[list[dict[str, Any]], str, str, dict[str, Any], str]:
    """解析 `codex exec --json` 的 JSONL 事件流。

    返回 (events, thread_id, final_message, usage, model)。
    注意：stderr 中常有 codex 自身的登录态刷新 401 噪声，不作为成功判据；
    成功判据 = exit code 0 + stdout 中出现 turn.completed + 拿到可解析的结构化 JSON。
    """
    events: list[dict[str, Any]] = []
    session_id = ""
    final_message = ""
    usage: dict[str, Any] = {}
    model = ""

    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        etype = str(ev.get("type", ""))
        if etype == "thread.started":
            session_id = str(ev.get("thread_id", ""))
            events.append({"type": etype, "thread_id": session_id})
        elif etype == "item.completed":
            item = ev.get("item") or {}
            item_type = str(item.get("type", ""))
            if item_type == "agent_message":
                final_message = str(item.get("text", "")) or final_message
            events.append({"type": etype, "item_type": item_type})
        elif etype == "turn.completed":
            raw_usage = ev.get("usage") or {}
            if isinstance(raw_usage, dict):
                usage = raw_usage
            events.append({"type": etype, "usage": usage})
        else:
            events.append({"type": etype})
        if isinstance(ev.get("model"), str):
            model = ev["model"]

    return events, session_id, final_message, usage, model


class CodexEngine:
    """Codex CLI（`codex exec`）无头适配器。

    默认复用运行环境里 `codex` 自己的模型配置（~/.codex/config.toml 或 CODEX_HOME），
    因此 cc-switch 等工具配置的自定义模型（如 deepseek-flash）会直接生效；
    只有在显式传入 model 时才追加 -m 覆盖。

    注意（实测结论）：Codex CLI 0.179 的 `--output-schema` 在自定义 responses 网关
    （如 cc-switch 本地代理）上会把模型输出压得很短（0-1 条风险、甚至 `...` 占位符），
    无论 alpha 还是稳定版都复现，而同一模型不带 `--output-schema` 时输出正常（14-15 条）。
    因此默认 `use_output_schema=False`：改为在 prompt 末尾附加 JSON Schema 契约，
    仍用 `-o` 抓最终消息，再用 `_extract_json` 解析。只有当你确认所用网关/模型
    的 `--output-schema` 路径工作正常时，才把 `use_output_schema` 设为 True。
    """

    kind = EngineKind.CODEX

    def __init__(
        self,
        *,
        model: str = "",
        sandbox: str = "read-only",
        timeout_seconds: float = 600.0,
        use_output_schema: bool = False,
        base_url: str = "",
        api_key: str = "",
        wire_api: str = "responses",
    ) -> None:
        self.model = model.strip()
        self.sandbox = sandbox
        self.timeout_seconds = timeout_seconds
        self.use_output_schema = use_output_schema
        self.base_url = base_url.strip()
        self.api_key = api_key.strip()
        self.wire_api = (wire_api or "responses").strip() or "responses"

    def build_extra_env(self) -> dict[str, str]:
        extra: dict[str, str] = {}
        if self.api_key:
            extra["OPENAI_API_KEY"] = self.api_key
        if self.base_url:
            extra["OPENAI_BASE_URL"] = self.base_url
        return extra

    def resolve_binary(self) -> str | None:
        return shutil.which("codex")

    def build_command(
        self,
        *,
        workdir: Path,
        schema_path: Path,
        last_message_path: Path,
        prompt: str,
    ) -> list[str]:
        binary = self.resolve_binary() or "codex"
        cmd = [
            binary,
            "exec",
            "--json",
            "--skip-git-repo-check",
            "-s",
            self.sandbox,
            "-C",
            str(workdir),
        ]
        if self.base_url:
            cmd += [
                "-c",
                "model_provider=inno_custom",
                "-c",
                "model_providers.inno_custom.name=inno_custom",
                "-c",
                f"model_providers.inno_custom.base_url={self.base_url}",
                "-c",
                "model_providers.inno_custom.env_key=OPENAI_API_KEY",
                "-c",
                f"model_providers.inno_custom.wire_api={self.wire_api or 'responses'}",
            ]
        if self.use_output_schema:
            cmd += ["--output-schema", str(schema_path)]
        cmd += ["-o", str(last_message_path)]
        if self.model:
            cmd += ["-m", self.model]
        cmd.append(prompt)
        return cmd

    def build_text_command(
        self,
        *,
        workdir: Path,
        last_message_path: Path,
        prompt: str,
    ) -> list[str]:
        """构造不带 `--output-schema` 的自由文本执行命令（用于 Markdown 蒸馏）。"""
        binary = self.resolve_binary() or "codex"
        cmd = [
            binary,
            "exec",
            "--json",
            "--skip-git-repo-check",
            "-s",
            self.sandbox,
            "-C",
            str(workdir),
        ]
        if self.base_url:
            cmd += [
                "-c",
                "model_provider=inno_custom",
                "-c",
                "model_providers.inno_custom.name=inno_custom",
                "-c",
                f"model_providers.inno_custom.base_url={self.base_url}",
                "-c",
                "model_providers.inno_custom.env_key=OPENAI_API_KEY",
                "-c",
                f"model_providers.inno_custom.wire_api={self.wire_api or 'responses'}",
            ]
        cmd += ["-o", str(last_message_path)]
        if self.model:
            cmd += ["-m", self.model]
        cmd.append(prompt)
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
                error="未找到 codex CLI：请安装 @openai/codex（npm i -g @openai/codex）并确认 PATH / 镜像内可用",
            )

        workdir = Path(workspace).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        engine_dir = workdir / ".inno-scout"
        engine_dir.mkdir(parents=True, exist_ok=True)
        last_message_path = engine_dir / "last_message.md"

        effective_timeout = float(timeout_seconds or self.timeout_seconds)
        cmd = self.build_text_command(
            workdir=workdir,
            last_message_path=last_message_path,
            prompt=prompt,
        )
        res = await run_cli_process(
            cmd,
            cwd=workdir,
            extra_env=self.build_extra_env(),
            timeout_seconds=effective_timeout,
        )

        events, thread_id, final_message, usage, model = parse_codex_jsonl(res.stdout)
        completed = any(e.get("type") == "turn.completed" for e in events)

        error: str | None = None
        if res.timed_out:
            error = f"codex exec 超时（>{effective_timeout:.0f}s），已终止进程树"
        elif res.exit_code != 0:
            error = f"codex exec 退出码 {res.exit_code}: {_tail(res.stderr) or final_message or 'no output'}"
        elif not completed:
            error = "codex exec 未正常完成（无 turn.completed 事件）"

        raw_text = ""
        if last_message_path.exists():
            raw_text = last_message_path.read_text(encoding="utf-8", errors="replace").strip()
        if not raw_text:
            raw_text = (final_message or "").strip()
        if error is None and not raw_text:
            error = "codex 未返回文本内容"

        return EngineRunResult(
            kind=self.kind.value,
            ok=error is None,
            exit_code=res.exit_code,
            raw_text=raw_text,
            final_message=final_message,
            session_id=thread_id,
            duration_ms=res.duration_ms,
            timed_out=res.timed_out,
            error=error,
            usage=usage,
            model=model,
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
                error="未找到 codex CLI：请安装 @openai/codex（npm i -g @openai/codex）并确认 PATH / 镜像内可用",
            )

        workdir = Path(workdir).resolve()
        engine_dir = workdir / ".inno-scout"
        engine_dir.mkdir(parents=True, exist_ok=True)
        schema_json = json.dumps(output_schema, ensure_ascii=False, indent=2)
        schema_path = engine_dir / "output_schema.json"
        last_message_path = engine_dir / "last_message.json"
        schema_path.write_text(schema_json, encoding="utf-8")

        effective_prompt = prompt
        if not self.use_output_schema:
            effective_prompt = prompt + _JSON_OUTPUT_INSTRUCTION + schema_json

        effective_timeout = float(timeout_seconds or self.timeout_seconds)
        cmd = self.build_command(
            workdir=workdir,
            schema_path=schema_path,
            last_message_path=last_message_path,
            prompt=effective_prompt,
        )
        res = await run_cli_process(
            cmd,
            cwd=workdir,
            extra_env=self.build_extra_env(),
            timeout_seconds=effective_timeout,
        )

        events, thread_id, final_message, usage, model = parse_codex_jsonl(res.stdout)
        completed = any(e.get("type") == "turn.completed" for e in events)

        error: str | None = None
        if res.timed_out:
            error = f"codex exec 超时（>{effective_timeout:.0f}s），已终止进程树"
        elif res.exit_code != 0:
            error = f"codex exec 退出码 {res.exit_code}: {_tail(res.stderr) or final_message or 'no output'}"
        elif not completed:
            error = "codex exec 未正常完成（无 turn.completed 事件）"

        structured: dict[str, Any] | None = None
        if last_message_path.exists():
            structured = _extract_json(last_message_path.read_text(encoding="utf-8"))
        if structured is None and final_message:
            structured = _extract_json(final_message)

        ok = error is None and structured is not None
        if error is None and not ok:
            error = "codex 未返回可解析的结构化 JSON"

        return EngineRunResult(
            kind=self.kind.value,
            ok=ok,
            exit_code=res.exit_code,
            structured=structured,
            final_message=final_message,
            session_id=thread_id,
            duration_ms=res.duration_ms,
            timed_out=res.timed_out,
            error=error,
            usage=usage,
            model=model,
            events=events,
            stderr_tail=_tail(res.stderr),
        )
