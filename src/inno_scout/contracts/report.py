from __future__ import annotations

import io
from typing import Any

from inno_scout.contracts.anchors import locate_quote
from inno_scout.contracts.models import ContractIndex, ReviewReport, RiskItem
from inno_scout.contracts.parser import iter_docx_paragraph_items

_SEVERITY_ZH = {"high": "高", "medium": "中", "low": "低", "none": "无"}


def render_markdown(report: ReviewReport, index: ContractIndex | None = None) -> str:
    """渲染 Markdown 审查报告（交付物之一）。"""
    high = sum(1 for r in report.risks if r.severity.value == "high")
    medium = sum(1 for r in report.risks if r.severity.value == "medium")
    low = sum(1 for r in report.risks if r.severity.value == "low")

    lines: list[str] = [f"# 合同审查报告：{report.title}", ""]
    lines.append(f"- 审查编号：#{report.review_id}")
    lines.append(f"- 文件：{report.filename}")
    lines.append(f"- 审查引擎：{report.runtime}")
    lines.append(f"- 生成时间：{report.generated_at.isoformat()}")
    lines.append(
        f"- 综合风险：**{report.overall_risk.value.upper()}**"
        f"（{_SEVERITY_ZH.get(report.overall_risk.value, report.overall_risk.value)}）"
    )
    lines.append(f"- 风险条目：{len(report.risks)} 条（高 {high} / 中 {medium} / 低 {low}）")
    if report.stats.model:
        lines.append(f"- 模型：{report.stats.model}")
    if report.stats.duration_ms:
        lines.append(f"- 耗时：{report.stats.duration_ms / 1000:.1f}s")
    if report.stats.cost_usd is not None:
        lines.append(f"- 成本：USD {report.stats.cost_usd:.4f}")

    lines += ["", "## 执行摘要", "", report.summary or "（无）", ""]

    lines += ["## 风险清单", ""]
    if not report.risks:
        lines += ["未发现需要提示的风险条目。", ""]
    for risk in report.risks:
        lines += [
            f"### {risk.id} · [{risk.severity.value.upper()}] {risk.title}",
            "",
            f"- 规则：{risk.rule_id or '（无）'} · 主题：{risk.topic}",
            f"- 定位：{risk.paragraph_id}",
            f"- 原文：「{risk.exact_quote}」",
            f"- 问题：{risk.issue or '（无）'}",
            f"- 建议：{risk.suggestion or '（无）'}",
        ]
        if risk.validation_note:
            lines.append(f"- 备注：{risk.validation_note}")
        lines.append("")

    if report.rejected_risks:
        lines += ["## 已剔除的候选风险（确定性锚点校验未通过）", ""]
        for risk in report.rejected_risks:
            lines.append(
                f"- [{risk.severity.value.upper()}] {risk.title} — 定位 {risk.paragraph_id or '?'}；"
                f"原因：{risk.validation_note}"
            )
        lines.append("")

    if report.triage is not None:
        triage = report.triage
        lines += ["## 分诊信息", ""]
        lines.append(f"- 合同类型：{triage.contract_type or '未知'}")
        if triage.parties:
            lines.append(f"- 合同双方：{'、'.join(triage.parties)}")
        if triage.missing_clauses:
            lines.append(f"- 疑似缺失条款：{'、'.join(triage.missing_clauses)}")
        if triage.focus_topics:
            lines.append(f"- 重点主题：{'、'.join(triage.focus_topics)}")
        if triage.summary:
            lines.append(f"- 分诊摘要：{triage.summary}")
        lines.append("")

    lines += ["## 审查统计与审计", ""]
    lines.append(
        f"- 段落数：{report.stats.paragraphs} · 表格数：{report.stats.tables} · "
        f"Playbook 规则数：{report.stats.rules_in_playbook}"
    )
    lines.append(
        f"- 候选风险：{report.stats.candidates} · 锚点校验通过：{report.stats.validated} · "
        f"剔除：{report.stats.rejected}"
    )
    if report.stats.input_tokens or report.stats.output_tokens:
        lines.append(
            f"- Token：输入 {report.stats.input_tokens} / 输出 {report.stats.output_tokens}"
        )
    if index is not None:
        lines.append(f"- 原件 SHA256：{index.sha256}")
    lines.append("")
    lines.append("> 本报告由 inno-scout 生成。所有风险条目均已通过 paragraph_id + exact_quote 确定性锚点校验。")
    lines.append("")
    return "\n".join(lines)


def _comment_text(risk: RiskItem) -> str:
    parts = [f"【inno-scout · {risk.severity.value.upper()}】{risk.title}"]
    if risk.rule_id:
        parts.append(f"规则: {risk.rule_id}")
    if risk.issue:
        parts.append(f"问题: {risk.issue}")
    if risk.suggestion:
        parts.append(f"建议: {risk.suggestion}")
    return "\n".join(parts)


def _runs_for_quote(paragraph: Any, exact_quote: str) -> list[Any] | None:
    """把 exact_quote 映射到覆盖它的连续 run 区间（用于挂载 Word 批注）。"""
    runs = list(paragraph.runs)
    if not runs:
        return None
    joined = "".join(run.text or "" for run in runs)
    located = locate_quote(joined, exact_quote)
    if located is None:
        return None
    start, end = located
    offsets: list[tuple[int, int]] = []
    cursor = 0
    for run in runs:
        length = len(run.text or "")
        offsets.append((cursor, cursor + length))
        cursor += length
    first: int | None = None
    last: int | None = None
    for i, (s, e) in enumerate(offsets):
        if e <= start or s >= end:
            continue
        if first is None:
            first = i
        last = i
    if first is None or last is None:
        return None
    return runs[first : last + 1]


def export_annotated_docx(original: bytes, report: ReviewReport) -> bytes:
    """把校验通过的风险条目以 Word 批注（comment）形式回写到原件副本。"""
    from docx import Document

    doc = Document(io.BytesIO(original))
    mapping = dict(iter_docx_paragraph_items(doc))
    for risk in report.risks:
        if not risk.validated:
            continue
        paragraph = mapping.get(risk.paragraph_id)
        if paragraph is None:
            continue
        runs = _runs_for_quote(paragraph, risk.exact_quote) or list(paragraph.runs)
        if not runs:
            continue
        try:
            doc.add_comment(runs, text=_comment_text(risk), author="inno-scout", initials="IS")
        except Exception:  # noqa: BLE001
            continue
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
