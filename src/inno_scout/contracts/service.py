from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import time
from pathlib import Path
from typing import Any

import httpx

from inno_scout.config import AppSettings
from inno_scout.contracts.anchors import assign_risk_ids, validate_risks
from inno_scout.contracts.models import (
    OverallRisk,
    ReviewRecord,
    ReviewReport,
    ReviewStats,
    ReviewStatus,
    RuntimeKind,
)
from inno_scout.contracts.parser import parse_contract
from inno_scout.contracts.playbook import default_playbook
from inno_scout.contracts.report import export_annotated_docx, render_markdown
from inno_scout.contracts.runtime.base import BaseContractRuntime, ContractReviewRequest
from inno_scout.contracts.runtime.builtin import BuiltinContractRuntime
from inno_scout.contracts.runtime.external import ExternalCliContractRuntime
from inno_scout.contracts.store import ContractStore
from inno_scout.engines import CLI_ENGINE_KINDS, probe_engine


def detect_source_type(filename: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".docx":
        return "docx"
    if suffix == ".pdf":
        return "pdf"
    return "text"


def decode_base64_content(content_base64: str) -> bytes:
    """解码上传的合同内容（支持 data URL 前缀与带空白换行的 base64）。"""
    raw = (content_base64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    raw = "".join(raw.split())
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("content_base64 不是合法的 base64 内容") from exc


class ContractReviewService:
    """合同审查编排服务：解析 → 路由 Runtime → 确定性锚点校验 → 交付物 → 回调。"""

    def __init__(self, settings: AppSettings, store: ContractStore, *, mock_ai: bool = False) -> None:
        self.settings = settings
        self.store = store
        self.mock_ai = mock_ai
        self._builtin = BuiltinContractRuntime(settings, mock_ai=mock_ai)
        self._tasks: set[asyncio.Task[Any]] = set()

    # --- runtimes ---

    def runtime_catalog(self) -> list[dict[str, Any]]:
        """返回可用 Runtime 清单（探测 CLI 是否安装）。"""
        builtin_detail = (
            "规则引擎兜底（MOCK_AI=true 或未配置 LLM_API_KEY）"
            if self._builtin.mock_ai
            else f"PydanticAI Multi-Agent + Tools（{self.settings.llm_model}）"
        )
        items: list[dict[str, Any]] = [
            {
                "kind": RuntimeKind.BUILTIN.value,
                "label": "内置多专家 Agent（PydanticAI）",
                "available": True,
                "version": "",
                "detail": builtin_detail,
                "default": True,
            }
        ]
        for kind in CLI_ENGINE_KINDS:
            probe = probe_engine(kind).model_dump(mode="json")
            probe["label"] = "Codex CLI 引擎" if kind == "codex" else "Claude Code CLI 引擎"
            probe["default"] = False
            items.append(probe)
        return items

    def _get_runtime(self, kind: str) -> BaseContractRuntime:
        if kind == RuntimeKind.BUILTIN.value:
            return self._builtin
        if kind in CLI_ENGINE_KINDS:
            return ExternalCliContractRuntime(kind, self.settings)
        raise ValueError(f"未知的审查引擎: {kind}")

    # --- create / start ---

    def create_review(
        self,
        *,
        title: str,
        filename: str,
        data: bytes,
        runtime: str = RuntimeKind.BUILTIN.value,
        project_id: int | None = None,
        callback_url: str = "",
    ) -> ReviewRecord:
        if not filename.strip():
            raise ValueError("filename 不能为空")
        max_bytes = max(1, int(self.settings.contract_max_upload_mb)) * 1024 * 1024
        if len(data) == 0:
            raise ValueError("上传内容为空")
        if len(data) > max_bytes:
            raise ValueError(f"上传文件超过 {self.settings.contract_max_upload_mb}MB 限制")
        runtime = (runtime or RuntimeKind.BUILTIN.value).strip()
        if runtime not in (RuntimeKind.BUILTIN.value, *CLI_ENGINE_KINDS):
            raise ValueError(f"未知的审查引擎: {runtime}")

        source_type = detect_source_type(filename)
        sha = hashlib.sha256(data).hexdigest()
        record = self.store.create_review(
            title=title.strip() or Path(filename).stem or "未命名合同",
            filename=filename,
            source_type=source_type,
            file_sha256=sha,
            runtime=runtime,
            project_id=project_id,
            callback_url=callback_url.strip(),
        )
        self.store.save_original(record.id, filename, data)
        self.store.add_audit(
            record.id,
            "uploaded",
            {"filename": filename, "bytes": len(data), "sha256": sha, "runtime": runtime},
        )
        return record

    def start_review(self, review_id: int) -> None:
        """在后台启动审查任务（API 层调用，不阻塞请求）。"""
        task = asyncio.create_task(self.run_review(review_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- main pipeline ---

    async def run_review(self, review_id: int) -> ReviewRecord:
        store = self.store
        record = store.get_review(review_id)
        if record is None:
            raise ValueError(f"审查记录不存在: {review_id}")

        started = time.perf_counter()
        store.update_status(review_id, ReviewStatus.RUNNING)
        store.add_audit(review_id, "runtime_started", {"runtime": record.runtime})

        try:
            original = store.read_original(review_id)
            if original is None:
                raise RuntimeError("找不到合同原件文件")

            index = parse_contract(record.filename, original)
            store.write_artifact_json(review_id, "index.json", index.model_dump(mode="json"))
            store.add_audit(
                review_id,
                "parsed",
                {
                    "paragraphs": len(index.paragraphs),
                    "tables": len(index.tables),
                    "chapters": len(index.chapters),
                    "definitions": len(index.definitions),
                    "total_chars": index.total_chars,
                },
            )

            playbook = default_playbook()
            runtime = self._get_runtime(record.runtime)
            request = ContractReviewRequest(
                review_id=review_id, title=record.title, index=index, playbook=playbook
            )
            outcome = await runtime.review(request)
            store.add_audit(
                review_id,
                "runtime_completed",
                {
                    "runtime": outcome.runtime,
                    "candidates": len(outcome.risks),
                    "model": outcome.model,
                    "usage": outcome.usage,
                    "trace": outcome.trace[:10],
                },
            )

            validated, rejected = validate_risks(outcome.risks, index, playbook)
            ranked = assign_risk_ids(validated, index)
            overall = OverallRisk.from_risks(ranked)
            duration_ms = round((time.perf_counter() - started) * 1000, 1)

            stats = ReviewStats(
                paragraphs=len(index.paragraphs),
                tables=len(index.tables),
                rules_in_playbook=len(playbook.rules),
                candidates=len(outcome.risks),
                validated=len(ranked),
                rejected=len(rejected),
                duration_ms=duration_ms,
                cost_usd=outcome.cost_usd,
                input_tokens=int(outcome.usage.get("input_tokens", 0) or 0),
                output_tokens=int(outcome.usage.get("output_tokens", 0) or 0),
                model=outcome.model,
            )
            report = ReviewReport(
                review_id=review_id,
                title=record.title,
                filename=record.filename,
                runtime=record.runtime,
                overall_risk=overall,
                summary=outcome.summary or "审查完成。",
                risks=ranked,
                rejected_risks=rejected,
                triage=outcome.triage,
                stats=stats,
            )
            store.save_report(report)
            store.add_audit(
                review_id, "anchors_validated", {"validated": len(ranked), "rejected": len(rejected)}
            )

            md = render_markdown(report, index)
            store.write_artifact(review_id, "report.md", md.encode("utf-8"))
            store.write_artifact_json(review_id, "report.json", report.model_dump(mode="json"))

            if record.source_type == "docx":
                try:
                    annotated = export_annotated_docx(original, report)
                    store.write_artifact(review_id, "annotated.docx", annotated)
                    store.add_audit(review_id, "docx_annotated", {"comments": len(ranked)})
                except Exception as exc:  # noqa: BLE001
                    store.add_audit(review_id, "docx_annotate_failed", {"error": str(exc)[:300]})

            store.add_audit(
                review_id,
                "completed",
                {"overall_risk": overall.value, "risks": len(ranked), "duration_ms": duration_ms},
            )
            refreshed = store.get_review(review_id)
            if record.callback_url:
                await self._send_callback(record.callback_url, report)
                refreshed = store.get_review(review_id)
            assert refreshed is not None
            return refreshed
        except Exception as exc:  # noqa: BLE001
            store.fail_review(review_id, str(exc))
            store.add_audit(review_id, "failed", {"error": str(exc)[:800]})
            failed = store.get_review(review_id)
            assert failed is not None
            return failed

    async def _send_callback(self, url: str, report: ReviewReport) -> None:
        payload = {
            "event": "contract_review.completed",
            "review_id": report.review_id,
            "title": report.title,
            "filename": report.filename,
            "runtime": report.runtime,
            "overall_risk": report.overall_risk.value,
            "summary": report.summary,
            "risks": [risk.model_dump(mode="json") for risk in report.risks],
        }
        headers = {"Content-Type": "application/json"}
        token = self.settings.contract_webhook_token.strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(url, json=payload, headers=headers)
            self.store.add_audit(
                report.review_id,
                "callback_sent",
                {"url": url[:200], "status": response.status_code},
            )
        except Exception as exc:  # noqa: BLE001
            self.store.add_audit(
                report.review_id,
                "callback_failed",
                {"url": url[:200], "error": str(exc)[:300]},
            )
