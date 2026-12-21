from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from inno_scout.contracts.models import ReviewStatus
from inno_scout.contracts.service import ContractReviewService


class ReviewScheduler:
    """合同审查沙箱队列：FIFO 排队 + 最多 max_concurrency 个沙箱并行（X 个槽位轮转）。

    每个 worker 对应一个"沙箱槽位"（slot: sandbox-1 … sandbox-X）；同一时刻最多 X 个审查在执行
    （docker 沙箱模式下即为最多 X 个沙箱容器同时在跑）。
    """

    def __init__(self, service: ContractReviewService, *, max_concurrency: int = 2) -> None:
        self.service = service
        self.max_concurrency = max(1, int(max_concurrency))
        self._queue: asyncio.Queue[int | None] = asyncio.Queue()
        self._workers: list[asyncio.Task[Any]] = []
        self._queued_ids: list[int] = []
        self._running: dict[int, str] = {}
        self._started = False

    # --- lifecycle ---

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        for index in range(self.max_concurrency):
            slot = f"sandbox-{index + 1}"
            self._workers.append(asyncio.create_task(self._worker(slot), name=f"review-{slot}"))

    async def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        for task in self._workers:
            task.cancel()
        for task in self._workers:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._workers.clear()

    # --- queue ops ---

    def enqueue(self, review_id: int, *, announce: bool = True) -> int:
        """入队一个审查任务，返回排队位置（1 起）。重复入队会被忽略。"""
        if not self._started:
            self.start()
        if review_id in self._running:
            return 0
        if review_id in self._queued_ids:
            return self._queued_ids.index(review_id) + 1
        self._queued_ids.append(review_id)
        position = len(self._queued_ids)
        self.service.store.update_status(review_id, ReviewStatus.QUEUED)
        if announce:
            self.service.store.add_audit(
                review_id,
                "queued",
                {"position": position, "max_concurrency": self.max_concurrency},
            )
        self._queue.put_nowait(review_id)
        return position

    def snapshot(self) -> dict[str, Any]:
        return {
            "max_concurrency": self.max_concurrency,
            "running": [
                {"review_id": review_id, "slot": slot}
                for review_id, slot in self._running.items()
            ],
            "queued": list(self._queued_ids),
            "idle_slots": max(0, self.max_concurrency - len(self._running)),
        }

    def resume_from_store(self) -> list[int]:
        """启动时恢复：pending/queued 任务重新入队；上次中断的 running 任务标记为失败。"""
        resumed: list[int] = []
        records = list(reversed(self.service.store.list_reviews(limit=500)))
        for record in records:
            if record.status == ReviewStatus.RUNNING:
                self.service.store.fail_review(record.id, "服务重启，审查任务被中断，请重新提交")
                self.service.store.add_audit(record.id, "failed", {"error": "interrupted by service restart"})
            elif record.status in (ReviewStatus.PENDING, ReviewStatus.QUEUED):
                self.enqueue(record.id, announce=False)
                resumed.append(record.id)
        return resumed

    # --- worker ---

    async def _worker(self, slot: str) -> None:
        while True:
            review_id = await self._queue.get()
            try:
                if review_id is None:
                    return
                with contextlib.suppress(ValueError):
                    self._queued_ids.remove(review_id)
                self._running[review_id] = slot
                try:
                    await self.service.run_review(review_id, slot=slot)
                except Exception:  # noqa: BLE001
                    # run_review 自身已把 failed 状态写库；这里只防止单个任务异常拖死 worker
                    pass
                finally:
                    self._running.pop(review_id, None)
            finally:
                self._queue.task_done()
