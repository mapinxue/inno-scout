from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from inno_scout.config import AppSettings
from inno_scout.contracts.anchors import assign_risk_ids, validate_risks
from inno_scout.contracts.models import (
    ContractIndex,
    OverallRisk,
    ReviewReport,
    ReviewStats,
    RuntimeKind,
)
from inno_scout.contracts.parser import parse_contract
from inno_scout.contracts.playbook import default_playbook
from inno_scout.contracts.runtime.base import BaseContractRuntime, ContractReviewRequest
from inno_scout.contracts.runtime.builtin import BuiltinContractRuntime
from inno_scout.contracts.runtime.external import ExternalCliContractRuntime
from inno_scout.engines import CLI_ENGINE_KINDS


def build_runtime(settings: AppSettings, kind: str, *, mock_ai: bool = False) -> BaseContractRuntime:
    """按 Runtime 类型构造执行器（内置 PydanticAI 或外部 CLI 引擎）。"""
    if kind == RuntimeKind.BUILTIN.value:
        return BuiltinContractRuntime(settings, mock_ai=mock_ai)
    if kind in CLI_ENGINE_KINDS:
        return ExternalCliContractRuntime(kind, settings)
    raise ValueError(f"未知的审查引擎: {kind}")


@dataclass
class ReviewComputation:
    """一次审查的纯计算结果（不落库、不写交付物），控制面进程内与沙箱容器共用。"""

    report: ReviewReport
    index: ContractIndex
    audit: list[dict[str, Any]] = field(default_factory=list)


async def compute_review(
    settings: AppSettings,
    *,
    review_id: int,
    title: str,
    filename: str,
    original: bytes,
    runtime: str,
    mock_ai: bool = False,
    knowledge_context: str = "",
) -> ReviewComputation:
    """解析 → Runtime 审查 → 确定性锚点校验 → 组装 ReviewReport（纯内存计算）。"""
    started = time.perf_counter()
    audit: list[dict[str, Any]] = []

    index = parse_contract(filename, original)
    audit.append(
        {
            "event": "parsed",
            "payload": {
                "paragraphs": len(index.paragraphs),
                "tables": len(index.tables),
                "chapters": len(index.chapters),
                "definitions": len(index.definitions),
                "total_chars": index.total_chars,
            },
        }
    )

    playbook = default_playbook()
    knowledge_text = (knowledge_context or "").strip()
    if knowledge_text:
        audit.append(
            {
                "event": "knowledge_mounted",
                "payload": {"chars": len(knowledge_text)},
            }
        )
    engine = build_runtime(settings, runtime, mock_ai=mock_ai)
    request = ContractReviewRequest(
        review_id=review_id,
        title=title,
        index=index,
        playbook=playbook,
        knowledge_context=knowledge_text,
    )
    outcome = await engine.review(request)
    audit.append(
        {
            "event": "runtime_completed",
            "payload": {
                "runtime": outcome.runtime,
                "candidates": len(outcome.risks),
                "model": outcome.model,
                "usage": outcome.usage,
                "trace": outcome.trace[:10],
            },
        }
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
        title=title,
        filename=filename,
        runtime=runtime,
        overall_risk=overall,
        summary=outcome.summary or "审查完成。",
        risks=ranked,
        rejected_risks=rejected,
        triage=outcome.triage,
        stats=stats,
    )
    audit.append(
        {"event": "anchors_validated", "payload": {"validated": len(ranked), "rejected": len(rejected)}}
    )
    return ReviewComputation(report=report, index=index, audit=audit)
