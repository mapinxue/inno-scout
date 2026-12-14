from __future__ import annotations

import asyncio
import signal
import socket
from typing import Any

import httpx
from rich.console import Console

from inno_scout import __version__
from inno_scout.collectors import DEFAULT_COLLECTORS
from inno_scout.config import PatrolConfig
from inno_scout.models import Observation

console = Console()


class TargetRunnerAgent:
    """部署在目标内网/宿主机上的轻量 Target Runner（单向出网 Pull 模式）。"""

    def __init__(
        self,
        *,
        server_url: str,
        token: str,
        poll_seconds: float = 10.0,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        self.token = token.strip()
        self.poll_seconds = max(2.0, poll_seconds)
        self.timeout_seconds = timeout_seconds
        self.hostname = socket.gethostname()
        self.capabilities = [c.name for c in DEFAULT_COLLECTORS]

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    async def _collect_for_config(self, patrol_config: PatrolConfig) -> list[Observation]:
        tasks = [
            collector.collect(target, patrol_config.defaults)
            for target in patrol_config.services
            for collector in DEFAULT_COLLECTORS
        ]
        if not tasks:
            return []
        batches = await asyncio.gather(*tasks)
        observations: list[Observation] = []
        for batch in batches:
            observations.extend(batch)
        return observations

    async def run_cycle(self) -> int:
        """执行一轮：心跳 -> 拉取任务 -> 本地采集 -> 上报控制面。返回已处理任务数。"""
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            # 1. 心跳
            hb = await client.post(
                f"{self.server_url}/api/runner-agent/heartbeat",
                headers=self._headers(),
                json={
                    "hostname": self.hostname,
                    "version": __version__,
                    "capabilities": self.capabilities,
                },
            )
            hb.raise_for_status()

            # 2. 拉取待执行任务
            poll = await client.post(
                f"{self.server_url}/api/runner-agent/poll",
                headers=self._headers(),
            )
            poll.raise_for_status()
            tasks_data: list[dict[str, Any]] = poll.json().get("tasks", [])

            processed = 0
            for raw_task in tasks_data:
                task_id = int(raw_task["id"])
                patrol_config = PatrolConfig.model_validate(raw_task["patrol_config"])
                console.print(
                    f"[cyan][runner][/cyan] Claimed task #{task_id} "
                    f"(project={patrol_config.patrol_name}, services={len(patrol_config.services)})"
                )
                try:
                    observations = await self._collect_for_config(patrol_config)
                    report_resp = await client.post(
                        f"{self.server_url}/api/runner-agent/tasks/{task_id}/report",
                        headers=self._headers(),
                        json={
                            "observations": [o.model_dump(mode="json") for o in observations],
                            "error": None,
                        },
                    )
                    report_resp.raise_for_status()
                    console.print(
                        f"[green][runner][/green] Reported task #{task_id} "
                        f"({len(observations)} observations)"
                    )
                except Exception as exc:
                    console.print(f"[red][runner][/red] Task #{task_id} failed: {exc}")
                    try:
                        await client.post(
                            f"{self.server_url}/api/runner-agent/tasks/{task_id}/report",
                            headers=self._headers(),
                            json={"observations": [], "error": str(exc)},
                        )
                    except Exception:
                        pass
                processed += 1

            return processed

    async def run_forever(self) -> None:
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass

        console.print(
            f"[bold green]inno-scout target runner started[/bold green] "
            f"(server={self.server_url}, host={self.hostname}, poll={self.poll_seconds}s)"
        )

        while not stop_event.is_set():
            try:
                await self.run_cycle()
            except Exception as exc:
                console.print(f"[yellow][runner][/yellow] Cycle error: {exc}")

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                continue

        console.print("[yellow][runner] Shutdown signal received, exiting.[/yellow]")
