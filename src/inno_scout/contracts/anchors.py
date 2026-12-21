from __future__ import annotations

import re

from inno_scout.contracts.models import ContractIndex, Playbook, RiskItem

_WS_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """忽略全部空白与大小写后的规范化文本（用于引用比对）。"""
    return _WS_RE.sub("", (text or "").replace("\u3000", "")).lower()


def locate_quote(paragraph_text: str, exact_quote: str) -> tuple[int, int] | None:
    """忽略空白差异，在段落原文中定位 exact_quote 的原始字符区间 [start, end)。"""
    text = paragraph_text or ""
    quote = (exact_quote or "").strip()
    if not quote:
        return None
    direct = text.find(quote)
    if direct >= 0:
        return direct, direct + len(quote)

    norm_chars: list[str] = []
    pos_map: list[int] = []
    for index, char in enumerate(text):
        if char.isspace() or char == "\u3000":
            continue
        norm_chars.append(char.lower())
        pos_map.append(index)
    norm_text = "".join(norm_chars)
    norm_quote = normalize_text(quote)
    if not norm_quote or not pos_map:
        return None
    start = norm_text.find(norm_quote)
    if start < 0:
        return None
    end = start + len(norm_quote) - 1
    return pos_map[start], pos_map[end] + 1


def validate_risks(
    risks: list[RiskItem],
    index: ContractIndex,
    playbook: Playbook,
) -> tuple[list[RiskItem], list[RiskItem]]:
    """确定性锚点校验：paragraph_id 必须存在，exact_quote 必须出自该段落原文。

    校验失败的候选风险不会进入最终报告，而是进入 rejected_risks 供审计追溯。
    """
    rule_ids = {rule.id for rule in playbook.rules}
    validated: list[RiskItem] = []
    rejected: list[RiskItem] = []
    for raw in risks:
        risk = raw.model_copy(deep=True)
        risk.validation_note = ""
        paragraph = index.get_paragraph(risk.paragraph_id)
        if paragraph is None:
            risk.validated = False
            risk.validation_note = f"段落 ID 不存在: {risk.paragraph_id or '(empty)'}"
            rejected.append(risk)
            continue
        if not (risk.exact_quote or "").strip():
            risk.validated = False
            risk.validation_note = "缺少原文引用 exact_quote"
            rejected.append(risk)
            continue
        located = locate_quote(paragraph.text, risk.exact_quote)
        if located is None:
            risk.validated = False
            risk.validation_note = "exact_quote 未在对应段落原文中出现（疑似改写或幻觉引用）"
            rejected.append(risk)
            continue
        start, end = located
        risk.exact_quote = paragraph.text[start:end]
        risk.paragraph_id = paragraph.id
        if risk.rule_id and risk.rule_id not in rule_ids:
            risk.validation_note = f"规则 {risk.rule_id} 不在 Playbook 中（已保留，请人工复核）"
        risk.validated = True
        validated.append(risk)
    return validated, rejected


def assign_risk_ids(validated: list[RiskItem], index: ContractIndex) -> list[RiskItem]:
    """按严重度降序 + 段落出现顺序排序，并分配 R-xxx 编号。"""
    order = {paragraph.id: paragraph.index for paragraph in index.paragraphs}

    def sort_key(item: RiskItem) -> tuple[int, int, str]:
        return (-item.severity.rank, order.get(item.paragraph_id, 10**9), item.title)

    ranked = sorted(validated, key=sort_key)
    for position, item in enumerate(ranked, start=1):
        item.id = f"R-{position:03d}"
    return ranked
