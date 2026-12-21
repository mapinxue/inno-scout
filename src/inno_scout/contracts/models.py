from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class RiskLevel(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        return {RiskLevel.HIGH: 3, RiskLevel.MEDIUM: 2, RiskLevel.LOW: 1}[self]


class OverallRisk(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"

    @classmethod
    def from_risks(cls, risks: list[RiskItem]) -> OverallRisk:
        if not risks:
            return cls.NONE
        top = max(risks, key=lambda item: item.severity.rank).severity
        return {RiskLevel.HIGH: cls.HIGH, RiskLevel.MEDIUM: cls.MEDIUM, RiskLevel.LOW: cls.LOW}[top]


class ReviewStatus(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class RuntimeKind(StrEnum):
    BUILTIN = "builtin"
    CODEX = "codex"
    CLAUDE_CODE = "claude_code"


class ParagraphNode(BaseModel):
    """合同中的一段原文（含确定性定位锚点 P-xxx）。"""

    id: str
    index: int
    text: str
    style: str = ""
    is_heading: bool = False
    heading_level: int = 0
    section_path: list[str] = Field(default_factory=list)
    table_id: str | None = None
    locator: dict[str, Any] = Field(default_factory=dict)


class TableNode(BaseModel):
    id: str
    index: int
    rows: list[list[str]] = Field(default_factory=list)
    cell_paragraph_ids: list[list[str]] = Field(default_factory=list)


class ChapterNode(BaseModel):
    id: str
    title: str
    level: int
    paragraph_id: str
    children: list[ChapterNode] = Field(default_factory=list)


class DefinitionTerm(BaseModel):
    term: str
    paragraph_id: str
    text: str


class ContractIndex(BaseModel):
    """确定性文档索引：章节树 + 段落 ID 锚点 + 表格/术语索引。"""

    contract_title: str = ""
    source_filename: str = ""
    source_type: str = "docx"
    sha256: str = ""
    paragraphs: list[ParagraphNode] = Field(default_factory=list)
    tables: list[TableNode] = Field(default_factory=list)
    chapters: list[ChapterNode] = Field(default_factory=list)
    definitions: list[DefinitionTerm] = Field(default_factory=list)
    total_chars: int = 0

    def get_paragraph(self, paragraph_id: str) -> ParagraphNode | None:
        pid = (paragraph_id or "").strip()
        if not pid:
            return None
        for paragraph in self.paragraphs:
            if paragraph.id == pid:
                return paragraph
        return None

    def to_markdown(self) -> str:
        """把带锚点的原文转成 Markdown（供外部 CLI 引擎阅读）。"""
        lines: list[str] = []
        for paragraph in self.paragraphs:
            text = paragraph.text.strip()
            if not text:
                continue
            prefix = f"[{paragraph.id}]"
            if paragraph.is_heading:
                hashes = "#" * min(max(paragraph.heading_level, 1), 6)
                lines.append(f"{hashes} {prefix} {text}")
            else:
                lines.append(f"{prefix} {text}")
            lines.append("")
        for table in self.tables:
            lines.append(f"[{table.id}] 表格：")
            for row in table.rows:
                cells = [c.replace("|", "\\|").replace("\n", " ") for c in row]
                lines.append("| " + " | ".join(cells) + " |")
            lines.append("")
        return "\n".join(lines).strip()

    def outline(self, preview_chars: int = 80) -> str:
        """给 LLM 的紧凑目录：段落 ID + 截断预览（长合同走工具检索，不塞全文）。"""
        lines: list[str] = []
        for paragraph in self.paragraphs:
            text = paragraph.text.strip()
            if not text:
                continue
            preview = text if len(text) <= preview_chars else text[:preview_chars] + "…"
            indent = "  " * max(0, (paragraph.heading_level - 1)) if paragraph.is_heading else ""
            lines.append(f"{indent}[{paragraph.id}] {preview}")
        for table in self.tables:
            rows_preview = " / ".join(" | ".join(r[:3]) for r in table.rows[:3])
            lines.append(f"[{table.id}] 表格 {len(table.rows)} 行：{rows_preview[:preview_chars]}")
        return "\n".join(lines)


class PlaybookRule(BaseModel):
    """Playbook 中的单条审查规则（我方立场 + 检查要点 + 默认风险级别）。"""

    id: str
    topic: str
    title: str
    stance: str
    check_hint: str
    default_severity: RiskLevel = RiskLevel.MEDIUM
    red_line: bool = False


class Playbook(BaseModel):
    name: str = "default-enterprise-playbook"
    version: str = "1.0"
    side: str = "甲方（采购方）"
    rules: list[PlaybookRule] = Field(default_factory=list)


class RiskItem(BaseModel):
    """单条合同风险条目：必须绑定真实 paragraph_id 与原文 exact_quote。"""

    id: str = ""
    rule_id: str | None = None
    topic: str = "other"
    severity: RiskLevel = RiskLevel.MEDIUM
    title: str
    paragraph_id: str
    exact_quote: str
    issue: str = ""
    suggestion: str = ""
    validated: bool = True
    validation_note: str = ""


class TriageInfo(BaseModel):
    contract_type: str = ""
    parties: list[str] = Field(default_factory=list)
    missing_clauses: list[str] = Field(default_factory=list)
    focus_topics: list[str] = Field(default_factory=list)
    summary: str = ""


class ReviewStats(BaseModel):
    paragraphs: int = 0
    tables: int = 0
    rules_in_playbook: int = 0
    candidates: int = 0
    validated: int = 0
    rejected: int = 0
    duration_ms: float = 0.0
    cost_usd: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


class ReviewReport(BaseModel):
    review_id: int
    title: str
    filename: str
    runtime: str = "builtin"
    overall_risk: OverallRisk = OverallRisk.NONE
    summary: str = ""
    risks: list[RiskItem] = Field(default_factory=list)
    rejected_risks: list[RiskItem] = Field(default_factory=list)
    triage: TriageInfo | None = None
    stats: ReviewStats = Field(default_factory=ReviewStats)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReviewRecord(BaseModel):
    """合同审查任务记录（列表/详情用元数据；完整报告见 ReviewReport）。"""

    id: int
    project_id: int | None = None
    title: str
    filename: str
    source_type: str = "docx"
    file_sha256: str = ""
    status: ReviewStatus = ReviewStatus.PENDING
    runtime: str = "builtin"
    knowledge_mounts: list[str] = Field(default_factory=list)
    overall_risk: str | None = None
    summary: str = ""
    risks_count: int = 0
    high_count: int = 0
    medium_count: int = 0
    low_count: int = 0
    error: str | None = None
    callback_url: str = ""
    duration_ms: float = 0.0
    cost_usd: float | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
