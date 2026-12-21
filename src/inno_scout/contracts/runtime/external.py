from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from inno_scout.config import AppSettings
from inno_scout.contracts.models import RiskItem, RiskLevel
from inno_scout.contracts.playbook import render_playbook_markdown
from inno_scout.contracts.runtime.base import (
    BaseContractRuntime,
    ContractReviewRequest,
    RuntimeOutcome,
)
from inno_scout.engines import EngineKind, create_cli_engine

CLI_PROMPT = (
    "请阅读当前目录下的 TASK.md，并严格按其要求完成合同审查："
    "阅读 CONTRACT.md、PLAYBOOK.md（以及若存在的 KNOWLEDGE.md）后，"
    "最终只输出符合 OUTPUT_SCHEMA.json 的 JSON。"
)

CLI_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "overall_risk": {"type": "string", "enum": ["high", "medium", "low", "none"]},
        "risks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rule_id": {"type": ["string", "null"]},
                    "topic": {"type": "string"},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "title": {"type": "string"},
                    "paragraph_id": {"type": "string"},
                    "exact_quote": {"type": "string"},
                    "issue": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": [
                    "rule_id",
                    "topic",
                    "severity",
                    "title",
                    "paragraph_id",
                    "exact_quote",
                    "issue",
                    "suggestion",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "overall_risk", "risks"],
    "additionalProperties": False,
}


class _CliRisk(BaseModel):
    rule_id: str | None = None
    topic: str = "other"
    severity: RiskLevel = RiskLevel.MEDIUM
    title: str
    paragraph_id: str
    exact_quote: str
    issue: str = ""
    suggestion: str = ""


class _CliPayload(BaseModel):
    summary: str = ""
    overall_risk: str = "none"
    risks: list[_CliRisk] = Field(default_factory=list)


def build_task_brief(request: ContractReviewRequest) -> str:
    """写入沙箱工作区的 TASK.md：外部 Agent 的任务书。"""
    has_knowledge = bool((request.knowledge_context or "").strip())
    knowledge_file_line = (
        "- KNOWLEDGE.md：企业知识库补充材料（合同模板 / 特定条款 / 红线要求），审查时必须一并参考\n"
        if has_knowledge
        else ""
    )
    steps: list[str] = ["通读 PLAYBOOK.md，逐条对照 CONTRACT.md 审查合同；"]
    if has_knowledge:
        steps.append(
            "同时通读 KNOWLEDGE.md（企业知识库补充材料），把其中的模板条款 / 红线 / 约束纳入审查依据；"
        )
    steps.append("找出所有违反 Playbook 立场、条款失衡、缺失或存在重大风险的条款；")
    steps.append(
        "每条风险必须给出：\n"
        "   - rule_id：对应的 Playbook 规则 ID（如 PB-LIA-01；无对应则 null）\n"
        "   - topic：payment / liability / termination / ip / confidentiality / compliance / dispute / other\n"
        "   - severity：high / medium / low（红线规则命中为 high）\n"
        "   - title：一句话风险标题\n"
        "   - paragraph_id：必须是 CONTRACT.md 中真实存在的 [P-xxx] 锚点\n"
        "   - exact_quote：从该段落逐字复制的原文（不得改写、不得省略、不得跨段拼接）\n"
        "   - issue：问题说明\n"
        "   - suggestion：具体可执行的修改建议"
    )
    steps.append("最多输出 15 条，按严重度排序；没有风险时 risks 输出 []；")
    steps.append("使用中文输出 summary / title / issue / suggestion；")
    steps.append("最终输出必须严格符合 OUTPUT_SCHEMA.json（只输出 JSON）。")
    numbered_steps = "\n".join(f"{idx}. {step}" for idx, step in enumerate(steps, start=1))
    return f"""你是企业合同审查专家。当前工作目录下有以下文件：
- CONTRACT.md：待审查合同全文，每个段落带有 [P-xxx] 锚点（必须以此 ID 与原文引用定位）
- PLAYBOOK.md：企业合同审查 Playbook（我方立场 + 检查要点 + 默认风险级别）
{knowledge_file_line}- OUTPUT_SCHEMA.json：你必须输出的 JSON Schema

任务：
{numbered_steps}

合同标题：{request.title}
合同段落数：{len(request.index.paragraphs)}
"""


def build_inline_prompt(request: ContractReviewRequest) -> str:
    """Codex 引擎的内联 prompt：把合同原文与 Playbook 直接塞进 prompt。

    实测：Codex CLI 0.179 在临时沙箱/非 ASCII 路径下读取工作区文件不可靠（会耗尽 token 后
    放弃），且 --output-schema 在自定义 responses 网关下会压扁输出；内联 prompt 则稳定产出
    14-15 条风险。Claude Code 的文件读取流程已实测有效，继续用 CLI_PROMPT。
    """
    knowledge = (request.knowledge_context or "").strip()
    knowledge_section = (
        f"\n\n===== KNOWLEDGE =====\n{knowledge}" if knowledge else ""
    )
    return (
        "你是资深企业合同审查专家。请逐条对照 PLAYBOOK 审查下面的 CONTRACT，找出所有违反 Playbook 立场、"
        "条款失衡、缺失或存在重大风险的条款并输出。\n"
        "要求：\n"
        "- rule_id：对应 PLAYBOOK 规则 ID（如 PB-LIA-01；无对应则 null）；\n"
        "- topic：payment / liability / termination / ip / confidentiality / compliance / dispute / other；\n"
        "- severity：high / medium / low（红线规则命中为 high）；\n"
        "- title：一句话风险标题；issue：问题说明；suggestion：具体可执行的修改建议；均用完整中文表述，禁止占位符；\n"
        "- paragraph_id：必须是 CONTRACT 中真实存在的 [P-xxx] 锚点；exact_quote：从该段落逐字复制的原文"
        "（不得改写、不得省略、不得跨段拼接）；\n"
        "- 最多 15 条，按严重度排序；没有风险时 risks 输出 []。\n\n"
        f"合同标题：{request.title}\n\n"
        f"===== CONTRACT =====\n{request.index.to_markdown()}\n\n"
        f"===== PLAYBOOK =====\n{render_playbook_markdown(request.playbook)}"
        f"{knowledge_section}"
    )


class ExternalCliContractRuntime(BaseContractRuntime):
    """路线 B：外部 Coding Agent CLI 执行引擎（codex / claude_code）。

    控制面创建临时沙箱工作区，写入 contract 全文（带段落锚点）、PLAYBOOK.md、
    OUTPUT_SCHEMA.json、TASK.md，然后无头调用 CLI 引擎并回收结构化 JSON。
    """

    def __init__(self, kind: str, settings: AppSettings) -> None:
        self.kind = kind
        self.name = kind
        self.settings = settings
        if kind == EngineKind.CODEX.value:
            model = settings.contract_codex_model
        elif kind == EngineKind.CLAUDE_CODE.value:
            model = settings.contract_claude_model
        else:
            raise ValueError(f"unsupported CLI engine kind: {kind}")
        self._configured_model = model
        self.engine = create_cli_engine(
            kind,
            model=model,
            timeout_seconds=settings.contract_engine_timeout_seconds,
        )

    async def review(self, request: ContractReviewRequest) -> RuntimeOutcome:
        configured_model = self._configured_model
        with tempfile.TemporaryDirectory(prefix=f"inno-scout-contract-{request.review_id}-") as tmp:
            workdir = Path(tmp)
            (workdir / "CONTRACT.md").write_text(request.index.to_markdown(), encoding="utf-8")
            (workdir / "PLAYBOOK.md").write_text(
                render_playbook_markdown(request.playbook), encoding="utf-8"
            )
            knowledge = (request.knowledge_context or "").strip()
            if knowledge:
                (workdir / "KNOWLEDGE.md").write_text(knowledge, encoding="utf-8")
            (workdir / "OUTPUT_SCHEMA.json").write_text(
                json.dumps(CLI_OUTPUT_SCHEMA, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (workdir / "TASK.md").write_text(build_task_brief(request), encoding="utf-8")

            prompt = (
                build_inline_prompt(request)
                if self.kind == EngineKind.CODEX.value
                else CLI_PROMPT
            )
            result = await self.engine.run_structured(
                prompt=prompt,
                workdir=workdir,
                output_schema=CLI_OUTPUT_SCHEMA,
            )

        if not result.ok or result.structured is None:
            raise RuntimeError(result.error or f"{self.kind} 引擎未返回结构化结果")

        try:
            payload = _CliPayload.model_validate(result.structured)
        except ValidationError as exc:
            raise RuntimeError(
                f"{self.kind} 引擎输出未通过 Schema 校验: {exc.errors()[:3]}"
            ) from exc

        risks = [
            RiskItem(
                rule_id=(item.rule_id or "").strip() or None,
                topic=(item.topic or "other").strip() or "other",
                severity=item.severity,
                title=(item.title or "").strip() or "未命名风险",
                paragraph_id=(item.paragraph_id or "").strip(),
                exact_quote=item.exact_quote or "",
                issue=(item.issue or "").strip(),
                suggestion=(item.suggestion or "").strip(),
            )
            for item in payload.risks
        ]
        usage = {
            str(key): int(value)
            for key, value in (result.usage or {}).items()
            if isinstance(value, (int, float))
        }
        trace = [
            {
                "step": "cli_engine",
                "kind": self.kind,
                "exit_code": result.exit_code,
                "duration_ms": result.duration_ms,
                "session_id": result.session_id,
                "events": result.events[:20],
            }
        ]
        return RuntimeOutcome(
            runtime=self.name,
            summary=payload.summary or f"{self.kind} 引擎已完成审查。",
            risks=risks,
            triage=None,
            usage=usage,
            trace=trace,
            model=result.model or configured_model,
            cost_usd=result.cost_usd,
            session_id=result.session_id,
        )
