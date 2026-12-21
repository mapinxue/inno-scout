from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from inno_scout.config import AppSettings
from inno_scout.contracts.pipeline import compute_review


class SandboxJobRequest(BaseModel):
    """沙箱容器审查请求 JSON 的结构。"""

    review_id: int
    title: str = ""
    filename: str = "contract"
    runtime: str = "builtin"
    original_rel: str
    knowledge_mounts: list[str] = Field(default_factory=list)
    knowledge_context: str = ""


def run_sandbox_job(*, request_path: Path, result_path: Path, data_root: Path) -> int:
    """在独立沙箱容器内执行一次合同审查计算，并将结果写入 result_path。

    请求 JSON（控制面写入）: {review_id, title, filename, runtime, original_rel,
                            knowledge_mounts, knowledge_context}
    结果 JSON（沙箱写出）: {ok: true, report: {...}, index: {...}, audit: [...]}
                        或 {ok: false, error: "..."}
    """
    request_path = Path(request_path)
    result_path = Path(result_path)
    data_root = Path(data_root)
    try:
        request = SandboxJobRequest.model_validate(
            json.loads(request_path.read_text(encoding="utf-8"))
        )
        review_id = request.review_id
        title = request.title
        filename = request.filename or "contract"
        runtime = request.runtime or "builtin"
        original_rel = request.original_rel

        root = data_root.resolve()
        original_path = (root / original_rel).resolve()
        if root not in original_path.parents and original_path != root:
            raise ValueError("original_rel 越界，拒绝读取")

        original = original_path.read_bytes()
        settings = AppSettings()
        comp = asyncio.run(
            compute_review(
                settings,
                review_id=review_id,
                title=title,
                filename=filename,
                original=original,
                runtime=runtime,
                mock_ai=settings.mock_ai,
                knowledge_context=request.knowledge_context,
            )
        )
        payload: dict[str, Any] = {
            "ok": True,
            "report": comp.report.model_dump(mode="json"),
            "index": comp.index.model_dump(mode="json"),
            "audit": comp.audit,
        }
        result_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return 0
    except Exception as exc:  # noqa: BLE001
        try:
            result_path.write_text(
                json.dumps({"ok": False, "error": str(exc)[:2000]}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            pass
        return 1
