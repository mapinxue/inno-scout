from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import time

from pydantic import BaseModel


class CliProcessResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float
    timed_out: bool = False


async def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    """超时后杀掉整个子进程树（CLI 往往会再派生 node 子进程）。"""
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/F",
                "/T",
                "/PID",
                str(proc.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    with contextlib.suppress(Exception):
        await asyncio.wait_for(proc.wait(), timeout=5)


async def run_cli_process(
    cmd: list[str],
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: dict[str, str] | None = None,
    extra_env: dict[str, str] | None = None,
    timeout_seconds: float = 600.0,
    stdin_text: str | None = None,
) -> CliProcessResult:
    """无头运行 CLI 子进程。

    - stdin 默认接 DEVNULL（codex exec / claude -p 在 stdin 是管道时会等待 EOF）；
    - extra_env 在 os.environ / env 之上合并覆盖（用于注入模型网关凭据）；
    - 超时后强制终止整个进程树，不允许 CLI 自身退避重试拖死调用方。
    """
    t0 = time.perf_counter()
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    subprocess_env: dict[str, str] | None = env
    if extra_env:
        base_env = dict(env) if env is not None else dict(os.environ)
        base_env.update({k: v for k, v in extra_env.items() if v is not None})
        subprocess_env = base_env

    stdin = asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=cwd,
        env=subprocess_env,
        stdin=stdin,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **kwargs,
    )

    timed_out = False
    try:
        out_b, err_b = await asyncio.wait_for(
            proc.communicate(stdin_text.encode("utf-8") if stdin_text is not None else None),
            timeout=max(1.0, float(timeout_seconds)),
        )
    except TimeoutError:
        timed_out = True
        await _kill_process_tree(proc)
        out_b, err_b = b"", b""
        with contextlib.suppress(Exception):
            out_b, err_b = await proc.communicate()

    return CliProcessResult(
        exit_code=int(proc.returncode if proc.returncode is not None else -1),
        stdout=out_b.decode("utf-8", errors="replace"),
        stderr=err_b.decode("utf-8", errors="replace"),
        duration_ms=round((time.perf_counter() - t0) * 1000, 1),
        timed_out=timed_out,
    )
