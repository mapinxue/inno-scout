from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from inno_scout.plugins.models import (
    PluginExecutionResult,
    PluginRecord,
    PluginRuntime,
    RuntimeEnvStatus,
)

MAX_OUTPUT_CHARS = 16_000


def probe_runtime_env() -> RuntimeEnvStatus:
    """探测后端容器/主机中 Python 与 Node.js(TypeScript) 运行环境是否就绪。"""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

    node_bin = shutil.which("node")
    node_available = False
    node_ver = ""
    if node_bin:
        try:
            proc = subprocess.run(
                [node_bin, "-v"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                node_ver = proc.stdout.strip()
                # Node 22+ 原生支持 --experimental-strip-types 运行 .ts
                major_str = node_ver.lstrip("v").split(".", 1)[0]
                node_available = major_str.isdigit() and int(major_str) >= 22
        except Exception:
            node_available = False

    return RuntimeEnvStatus(
        python_available=True,
        python_version=py_ver,
        typescript_available=node_available,
        typescript_version=node_ver,
    )


def _try_parse_json(stdout: str) -> dict[str, Any] | list[Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, (dict, list)):
            return parsed
    except json.JSONDecodeError:
        pass
    # 如果前面打印了日志，尝试解析最后一行 JSON
    for line in reversed(text.splitlines()):
        clean = line.strip()
        if clean.startswith(("{", "[")):
            try:
                parsed = json.loads(clean)
                if isinstance(parsed, (dict, list)):
                    return parsed
            except json.JSONDecodeError:
                continue
    return None


def _build_sandbox_env(
    plugin: PluginRecord,
    secrets_map: dict[str, str],
    input_payload: dict[str, Any],
) -> dict[str, str]:
    """构造隔离环境变量：绝不泄露主进程 LLM_API_KEY / INTERNAL_API_TOKEN / ADMIN_PASSWORD。"""
    safe_env: dict[str, str] = {}
    for allowed_key in ("PATH", "LANG", "LC_ALL", "TZ", "SSL_CERT_FILE"):
        val = os.environ.get(allowed_key)
        if val:
            safe_env[allowed_key] = val

    safe_env["PYTHONUNBUFFERED"] = "1"
    safe_env["PLUGIN_SLUG"] = plugin.slug
    safe_env["PLUGIN_NAME"] = plugin.name
    safe_env["PLUGIN_INPUT_JSON"] = json.dumps(input_payload, ensure_ascii=False)

    # 仅注入当前插件自己的 API Keys
    for k, v in secrets_map.items():
        safe_env[k] = v
    return safe_env


async def execute_plugin(
    plugin: PluginRecord,
    *,
    secrets_map: dict[str, str],
    input_payload: dict[str, Any] | None = None,
) -> PluginExecutionResult:
    """在独立临时目录中执行 Python 或 TypeScript 插件脚本。"""
    payload = input_payload or {}
    t0 = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix=f"scout-plugin-{plugin.slug}-") as tmpdir:
        work_dir = Path(tmpdir)
        (work_dir / "plugin.md").write_text(plugin.plugin_md, encoding="utf-8")

        if plugin.runtime == PluginRuntime.PYTHON:
            entry = work_dir / "main.py"
            entry.write_text(plugin.script_code, encoding="utf-8")
            cmd = [sys.executable, str(entry)]
        else:
            node_bin = shutil.which("node")
            if not node_bin:
                return PluginExecutionResult(
                    ok=False,
                    exit_code=127,
                    duration_ms=0.0,
                    stderr="TypeScript runtime unavailable: Node.js 22+ is not installed.",
                    runtime=plugin.runtime,
                )
            entry = work_dir / "main.ts"
            entry.write_text(plugin.script_code, encoding="utf-8")
            cmd = [node_bin, "--experimental-strip-types", "--no-warnings", str(entry)]

        env = _build_sandbox_env(plugin, secrets_map, payload)
        env["HOME"] = tmpdir

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=tmpdir,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(),
                timeout=float(plugin.timeout_seconds),
            )
            exit_code = int(proc.returncode or 0)
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            elapsed = round((time.perf_counter() - t0) * 1000, 1)
            return PluginExecutionResult(
                ok=False,
                exit_code=124,
                duration_ms=elapsed,
                stderr=f"Plugin execution timed out after {plugin.timeout_seconds}s.",
                runtime=plugin.runtime,
            )

    elapsed = round((time.perf_counter() - t0) * 1000, 1)
    stdout_str = stdout_bytes.decode("utf-8", errors="replace")[:MAX_OUTPUT_CHARS]
    stderr_str = stderr_bytes.decode("utf-8", errors="replace")[:MAX_OUTPUT_CHARS]

    return PluginExecutionResult(
        ok=exit_code == 0,
        exit_code=exit_code,
        duration_ms=elapsed,
        stdout=stdout_str,
        stderr=stderr_str,
        parsed_json=_try_parse_json(stdout_str),
        runtime=plugin.runtime,
    )
