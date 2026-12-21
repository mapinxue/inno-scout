from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

from inno_scout.ai import build_chat_model
from inno_scout.config import AppSettings
from inno_scout.contracts.models import (
    ContractIndex,
    Playbook,
    RiskItem,
    RiskLevel,
    TriageInfo,
)
from inno_scout.contracts.playbook import lookup_rules
from inno_scout.contracts.runtime.base import (
    BaseContractRuntime,
    ContractReviewRequest,
    RuntimeOutcome,
)

# ---------------------------------------------------------------------------
# PydanticAI 输出 Schema
# ---------------------------------------------------------------------------


class _RiskDraft(BaseModel):
    rule_id: str | None = None
    topic: str = "other"
    severity: RiskLevel = RiskLevel.MEDIUM
    title: str
    paragraph_id: str
    exact_quote: str
    issue: str = ""
    suggestion: str = ""


class _TriageOutput(BaseModel):
    contract_type: str = ""
    parties: list[str] = Field(default_factory=list)
    missing_clauses: list[str] = Field(default_factory=list)
    focus_topics: list[str] = Field(default_factory=list)
    summary: str = ""


class _ExpertOutput(BaseModel):
    risks: list[_RiskDraft] = Field(default_factory=list)


class _ArbitrationOutput(BaseModel):
    overall_risk: str = "none"
    summary: str = ""
    risks: list[_RiskDraft] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 工具依赖与 @agent.tool 合同工具集
# ---------------------------------------------------------------------------


@dataclass
class ContractDeps:
    index: ContractIndex
    playbook: Playbook


def _search_score(text: str, query: str) -> int:
    haystack = (text or "").lower()
    needle = (query or "").strip().lower()
    if not needle:
        return 0
    score = 0
    if needle in haystack:
        score += 10
    for token in re.split(r"[\s,，。;；、/]+", needle):
        if len(token) >= 2 and token in haystack:
            score += 3
    if score == 0 and len(needle) >= 2:
        # 中文长查询退化：按二元字符片段累计命中
        for i in range(len(needle) - 1):
            bigram = needle[i : i + 2]
            if bigram in haystack:
                score += 1
    return score


def search_clauses(ctx: RunContext[ContractDeps], query: str, limit: int = 5) -> list[dict[str, Any]]:
    """按关键词在合同全文中检索条款段落，返回最相关的 paragraph_id、原文片段与所属章节路径。"""
    top_n = max(1, min(int(limit or 5), 15))
    scored: list[tuple[int, Any]] = []
    for paragraph in ctx.deps.index.paragraphs:
        score = _search_score(paragraph.text, query)
        if score > 0:
            scored.append((score, paragraph))
    scored.sort(key=lambda item: (-item[0], item[1].index))
    return [
        {
            "paragraph_id": paragraph.id,
            "score": score,
            "text": paragraph.text[:400],
            "section_path": paragraph.section_path,
            "is_heading": paragraph.is_heading,
        }
        for score, paragraph in scored[:top_n]
    ]


def read_clause(ctx: RunContext[ContractDeps], paragraph_id: str) -> dict[str, Any]:
    """读取指定 paragraph_id 的完整原文、所属章节路径以及相邻段落 ID。"""
    paragraph = ctx.deps.index.get_paragraph(paragraph_id)
    if paragraph is None:
        return {"error": f"段落 {paragraph_id} 不存在", "available_examples": [p.id for p in ctx.deps.index.paragraphs[:5]]}
    neighbors = []
    for offset in (-1, 1):
        idx = paragraph.index - 1 + offset
        if 0 <= idx < len(ctx.deps.index.paragraphs):
            neighbors.append(ctx.deps.index.paragraphs[idx].id)
    return {
        "paragraph_id": paragraph.id,
        "text": paragraph.text,
        "section_path": paragraph.section_path,
        "is_heading": paragraph.is_heading,
        "table_id": paragraph.table_id,
        "neighbor_paragraph_ids": neighbors,
    }


def cross_reference(ctx: RunContext[ContractDeps], ref: str) -> list[dict[str, Any]]:
    """查找合同中引用/提及某个条款编号或术语的所有段落（例如 '第 12.3 条'、'4.2'、'保密信息'）。"""
    needle = (ref or "").strip()
    if not needle:
        return []
    hits: list[dict[str, Any]] = []
    for paragraph in ctx.deps.index.paragraphs:
        if needle in paragraph.text:
            hits.append(
                {
                    "paragraph_id": paragraph.id,
                    "text": paragraph.text[:300],
                    "section_path": paragraph.section_path,
                }
            )
    return hits[:20]


def lookup_playbook(ctx: RunContext[ContractDeps], topic: str) -> list[dict[str, Any]]:
    """查询 Playbook 规则。topic 可为 payment / liability / termination / ip / confidentiality / compliance / dispute / other，或任意关键词。"""
    rules = lookup_rules(ctx.deps.playbook, topic)
    return [
        {
            "id": rule.id,
            "topic": rule.topic,
            "title": rule.title,
            "stance": rule.stance,
            "check_hint": rule.check_hint,
            "default_severity": rule.default_severity.value,
            "red_line": rule.red_line,
        }
        for rule in rules
    ]


def check_definitions(ctx: RunContext[ContractDeps], term: str) -> list[dict[str, Any]]:
    """查询合同中某术语的定义条款（定义所在段落 ID 与原文），用于核对专有名词与交叉引用。"""
    needle = (term or "").strip()
    if not needle:
        return []
    results: list[dict[str, Any]] = []
    for definition in ctx.deps.index.definitions:
        if needle in definition.term or needle in definition.text:
            results.append(
                {
                    "term": definition.term,
                    "paragraph_id": definition.paragraph_id,
                    "text": definition.text,
                }
            )
    if results:
        return results[:10]
    for paragraph in ctx.deps.index.paragraphs:
        if needle in paragraph.text and any(k in paragraph.text for k in ("指", "定义", "所称")):
            results.append({"term": needle, "paragraph_id": paragraph.id, "text": paragraph.text[:300]})
    return results[:10]


# ---------------------------------------------------------------------------
# Prompts 与专家分组
# ---------------------------------------------------------------------------

TRIAGE_SYSTEM_PROMPT = """你是一名资深企业法务，负责对合同做快速分诊。
请阅读合同内容，输出：
- contract_type：合同类型（如 采购合同 / 服务合同 / SaaS 订阅协议 / 劳动合同 / 保密协议 等）；
- parties：合同双方名称列表；
- missing_clauses：从常见必备条款（保密、违约责任、争议解决、知识产权、付款、终止/解除、不可抗力、数据合规）中列出本合同缺失的项；
- focus_topics：最需重点审查的 Playbook 主题列表，取值仅限 payment、liability、termination、ip、confidentiality、compliance、dispute、other；
- summary：1-2 句中文概述。
只依据合同原文判断，不要臆造。"""

EXPERT_SYSTEM_PROMPT = """你是一名资深合同审查专家，严格按照企业 Playbook 逐条审查合同条款。
工作方法：
1. 先看给你列出的本组 Playbook 规则，再用工具在合同中定位相关条款；
2. 可用工具：search_clauses（关键词检索）、read_clause（读全文）、cross_reference（追交叉引用）、lookup_playbook（查规则）、check_definitions（查术语定义）；
3. 每条风险必须给出真实存在的 paragraph_id 与从该段落逐字复制的 exact_quote（不得改写、不得省略、不得拼接不同段落）；
4. 只报告有 Playbook 依据或明显缺失/失衡的问题，宁缺毋滥；无问题时 risks 返回空数组；
5. severity 只能取 high / medium / low；红线规则命中时为 high；
6. 每条风险的字段：rule_id（可为 null）、topic、severity、title、paragraph_id、exact_quote、issue（问题是什么）、suggestion（具体可执行的修改建议）。"""

ARBITER_SYSTEM_PROMPT = """你是首席合同审查仲裁官。你会收到分诊信息与三个专家（商务付款 / 违约与责任 / 知产合规）给出的候选风险 JSON。
请完成：
1. 合并重复项：同一条款同一问题只保留一条，优先保留依据更充分、描述更准确的；
2. 剔除误报、与 Playbook 无关或依据薄弱的条目；
3. 按 Playbook 校准 severity（红线规则命中应为 high）；
4. 最多保留 15 条，按严重度与影响面排序；
5. 原样保留被保留风险的 paragraph_id 与 exact_quote（必须逐字来自合同原文，禁止改写）；
6. 输出 overall_risk（high / medium / low / none）与 2-4 句中文 summary。"""

EXPERT_GROUPS: dict[str, dict[str, Any]] = {
    "commercial": {
        "label": "商务与付款",
        "topics": ["payment"],
        "instruction": "重点审查付款节点/比例、验收与付款挂钩、逾期付款责任、发票与税务等商务条款。",
    },
    "liability": {
        "label": "违约与责任",
        "topics": ["liability", "termination"],
        "instruction": "重点审查违约金、赔偿范围与责任上限、免责与不可抗力、单方解除权、自动续约与提前解约等条款。",
    },
    "ip_compliance": {
        "label": "知产与合规",
        "topics": ["ip", "confidentiality", "compliance", "dispute", "other"],
        "instruction": "重点审查知识产权归属与授权、保密义务、数据合规与个人信息、反腐败、争议解决与管辖、合同转让以及缺失的必备条款。",
    },
}


def _contract_digest(index: ContractIndex, *, full_chars: int = 12000) -> str:
    """短合同直接给带锚点的全文；长合同只给紧凑目录，让 Agent 用工具按需检索。"""
    if index.total_chars <= full_chars:
        return "\n".join(f"[{p.id}] {p.text}" for p in index.paragraphs if p.text.strip())
    return index.outline(preview_chars=70)


def _rules_text(playbook: Playbook, topics: set[str]) -> str:
    lines = []
    for rule in playbook.rules:
        if rule.topic not in topics:
            continue
        flag = "【红线】" if rule.red_line else ""
        lines.append(
            f"- {rule.id} {flag}{rule.title}（默认 {rule.default_severity.value}）\n"
            f"  立场：{rule.stance}\n  检查：{rule.check_hint}"
        )
    return "\n".join(lines) or "（无对应规则）"


def _knowledge_section(request: ContractReviewRequest) -> str:
    context = (request.knowledge_context or "").strip()
    if not context:
        return ""
    return (
        "\n\n===== 企业知识库参考（合同模板 / 特定条款 / 红线要求，请作为审查依据一并参考） =====\n"
        f"{context}"
    )


def _build_triage_prompt(request: ContractReviewRequest, digest: str) -> str:
    return (
        f"合同名称：{request.title}\n"
        f"段落数：{len(request.index.paragraphs)}；总字数：{request.index.total_chars}\n\n"
        f"合同正文（带 [P-xxx] 段落锚点）：\n{digest}"
        f"{_knowledge_section(request)}"
    )


def _build_expert_prompt(
    group_key: str,
    request: ContractReviewRequest,
    triage: TriageInfo,
    digest: str,
) -> str:
    group = EXPERT_GROUPS[group_key]
    topics = set(group["topics"])
    return (
        f"合同名称：{request.title}\n"
        f"分诊类型：{triage.contract_type or '未知'}；疑似缺失条款：{', '.join(triage.missing_clauses) or '无'}\n"
        f"你的专家角色：{group['label']}专家。{group['instruction']}\n\n"
        f"本组 Playbook 规则：\n{_rules_text(request.playbook, topics)}\n\n"
        f"合同正文（带 [P-xxx] 段落锚点；若为目录请用 search_clauses / read_clause 精确阅读原文）：\n{digest}\n\n"
        f"{_knowledge_section(request)}\n\n"
        f"请输出本组发现的风险（没有则 risks 为空数组）。所有 paragraph_id 与 exact_quote 必须来自上面的合同原文。"
    )


def _build_arbiter_prompt(
    request: ContractReviewRequest,
    triage: TriageInfo,
    candidates: list[RiskItem],
) -> str:
    payload = [
        {
            "rule_id": c.rule_id,
            "topic": c.topic,
            "severity": c.severity.value,
            "title": c.title,
            "paragraph_id": c.paragraph_id,
            "exact_quote": c.exact_quote,
            "issue": c.issue,
            "suggestion": c.suggestion,
        }
        for c in candidates
    ]
    return (
        f"合同名称：{request.title}\n"
        f"合同类型：{triage.contract_type or '未知'}\n"
        f"疑似缺失条款：{', '.join(triage.missing_clauses) or '无'}\n"
        f"分诊摘要：{triage.summary}\n\n"
        f"候选风险（共 {len(candidates)} 条，JSON）：\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        "请合并去重、剔除误报、校准等级，输出最终 JSON。"
    )


def _draft_to_risk(draft: _RiskDraft) -> RiskItem:
    return RiskItem(
        rule_id=(draft.rule_id or "").strip() or None,
        topic=(draft.topic or "other").strip() or "other",
        severity=draft.severity,
        title=(draft.title or "").strip() or "未命名风险",
        paragraph_id=(draft.paragraph_id or "").strip(),
        exact_quote=draft.exact_quote or "",
        issue=(draft.issue or "").strip(),
        suggestion=(draft.suggestion or "").strip(),
    )


def _accumulate_usage(bucket: dict[str, int], result: Any) -> None:
    try:
        usage = result.usage()
    except Exception:  # noqa: BLE001
        return
    bucket["input_tokens"] = bucket.get("input_tokens", 0) + int(getattr(usage, "input_tokens", 0) or 0)
    bucket["output_tokens"] = bucket.get("output_tokens", 0) + int(getattr(usage, "output_tokens", 0) or 0)
    bucket["requests"] = bucket.get("requests", 0) + int(getattr(usage, "requests", 0) or 0)
    bucket["tool_calls"] = bucket.get("tool_calls", 0) + int(getattr(usage, "tool_calls", 0) or 0)


# ---------------------------------------------------------------------------
# 确定性规则引擎兜底（MOCK_AI=true 或未配置 LLM_API_KEY 时使用）
# ---------------------------------------------------------------------------

_RULE_KEYWORD_HINTS: dict[str, tuple[str, ...]] = {
    "PB-PAY-01": ("预付款", "付款", "支付", "结算"),
    "PB-LIA-01": ("违约金",),
    "PB-LIA-02": ("赔偿", "间接损失", "可得利益"),
    "PB-LIA-03": ("责任上限", "赔偿上限", "累计上限"),
    "PB-TER-01": ("解除", "终止"),
    "PB-TER-02": ("自动续约", "自动续期", "自动续展"),
    "PB-TER-03": ("提前解除", "提前终止"),
    "PB-IP-01": ("知识产权", "著作权", "专利"),
    "PB-CONF-01": ("保密",),
    "PB-COM-01": ("个人信息", "数据安全", "数据出境"),
    "PB-DIS-01": ("管辖", "仲裁", "诉讼"),
    "PB-GEN-02": ("转让", "分包"),
}

_REQUIRED_CLAUSES: dict[str, tuple[str, ...]] = {
    "保密": ("保密",),
    "违约责任": ("违约",),
    "争议解决": ("争议", "仲裁", "诉讼"),
    "知识产权": ("知识产权", "著作权", "专利"),
    "付款": ("付款", "支付"),
    "终止/解除": ("解除", "终止"),
}


def _pick_sentence(text: str, keyword: str) -> str:
    parts = [s.strip() for s in re.split(r"(?<=[。；;！？!?])", text) if s.strip()]
    for part in parts:
        if keyword in part:
            return part
    return keyword


def _max_percent(text: str) -> float | None:
    nums = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*%", text)]
    return max(nums) if nums else None


def rule_based_review(request: ContractReviewRequest) -> RuntimeOutcome:
    """无 LLM 时的确定性规则引擎：关键词 + 数值启发式，产物同样走锚点校验。"""
    index = request.index
    rules_by_id = {rule.id: rule for rule in request.playbook.rules}
    paragraphs = [p for p in index.paragraphs if not p.is_heading and len(p.text) >= 12]
    risks: list[RiskItem] = []

    for rule_id, keywords in _RULE_KEYWORD_HINTS.items():
        rule = rules_by_id.get(rule_id)
        if rule is None:
            continue
        best: tuple[str, str, int] | None = None
        for paragraph in paragraphs:
            for keyword in keywords:
                if keyword in paragraph.text:
                    sentence = _pick_sentence(paragraph.text, keyword)
                    score = paragraph.text.count(keyword) * 10 + len(sentence)
                    if best is None or score > best[2]:
                        best = (paragraph.id, sentence, score)
                    break
        if best is None:
            continue
        paragraph_id, quote, _ = best
        severity = rule.default_severity
        issue = f"命中 Playbook 规则 {rule.id}（{rule.title}）：{rule.check_hint}"
        if rule_id == "PB-LIA-01":
            pct = _max_percent(quote)
            if pct is not None and pct > 20:
                severity = RiskLevel.HIGH
                issue = f"违约金比例约 {pct:.0f}%，超过 20% 红线。{rule.check_hint}"
        risks.append(
            RiskItem(
                rule_id=rule.id,
                topic=rule.topic,
                severity=severity,
                title=f"{rule.title}需复核",
                paragraph_id=paragraph_id,
                exact_quote=quote,
                issue=issue,
                suggestion=f"按我方立场复核并修订：{rule.stance}",
            )
        )

    all_text = "\n".join(p.text for p in index.paragraphs)
    anchor = next((p for p in index.paragraphs if p.text.strip()), None)
    missing: list[str] = []
    if anchor is not None:
        for clause_name, keywords in _REQUIRED_CLAUSES.items():
            if not any(k in all_text for k in keywords):
                missing.append(clause_name)
                risks.append(
                    RiskItem(
                        rule_id="PB-GEN-01",
                        topic="other",
                        severity=RiskLevel.MEDIUM,
                        title=f"疑似缺少必备条款：{clause_name}",
                        paragraph_id=anchor.id,
                        exact_quote=anchor.text[:60],
                        issue=f"全文未检索到与「{clause_name}」相关的条款。",
                        suggestion=f"建议补充 {clause_name} 条款，或确认已通过附件/其他协议约定。",
                    )
                )

    triage = TriageInfo(
        contract_type="规则引擎（未调用 LLM）",
        missing_clauses=missing,
        focus_topics=["payment", "liability", "termination", "ip", "confidentiality", "compliance", "dispute"],
        summary=f"规则引擎兜底：共扫描 {len(index.paragraphs)} 个段落，命中 {len(risks)} 条候选风险，待人工复核。",
    )
    return RuntimeOutcome(
        runtime="builtin",
        summary=f"（规则引擎兜底）共扫描 {len(index.paragraphs)} 个段落，命中 {len(risks)} 条候选风险，均为关键词/数值启发式结果，建议人工复核。",
        risks=risks,
        triage=triage,
        usage={},
        trace=[{"step": "rule_based", "ok": True, "candidates": len(risks)}]
        + (
            [{"step": "knowledge_context", "chars": len(request.knowledge_context.strip())}]
            if (request.knowledge_context or "").strip()
            else []
        ),
        model="rule-based",
    )


# ---------------------------------------------------------------------------
# 内置 Runtime：PydanticAI 多专家 + 工具闭环
# ---------------------------------------------------------------------------


class BuiltinContractRuntime(BaseContractRuntime):
    """路线 A：内置 PydanticAI Multi-Agent + Tools Runtime（默认）。"""

    name = "builtin"

    def __init__(self, settings: AppSettings, *, mock_ai: bool = False) -> None:
        self.settings = settings
        self.mock_ai = mock_ai or not bool(settings.llm_api_key.strip())
        self.model_name = "rule-based" if self.mock_ai else settings.llm_model
        self._triage_agent: Agent[Any, _TriageOutput] | None = None
        self._expert_agents: dict[str, Agent[ContractDeps, _ExpertOutput]] = {}
        self._arbiter_agent: Agent[Any, _ArbitrationOutput] | None = None

        if self.mock_ai:
            return

        chat_model = build_chat_model(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
        self._triage_agent = Agent(
            model=chat_model,
            output_type=_TriageOutput,
            instructions=TRIAGE_SYSTEM_PROMPT,
            retries=2,
            model_settings={"temperature": 0.1},
        )
        self._arbiter_agent = Agent(
            model=chat_model,
            output_type=_ArbitrationOutput,
            instructions=ARBITER_SYSTEM_PROMPT,
            retries=2,
            model_settings={"temperature": 0.1},
        )
        for group_key in EXPERT_GROUPS:
            expert: Agent[ContractDeps, _ExpertOutput] = Agent(
                model=chat_model,
                deps_type=ContractDeps,
                output_type=_ExpertOutput,
                instructions=EXPERT_SYSTEM_PROMPT,
                retries=2,
                model_settings={"temperature": 0.1},
            )
            expert.tool(search_clauses)
            expert.tool(read_clause)
            expert.tool(cross_reference)
            expert.tool(lookup_playbook)
            expert.tool(check_definitions)
            self._expert_agents[group_key] = expert

    async def review(self, request: ContractReviewRequest) -> RuntimeOutcome:
        if self.mock_ai:
            return rule_based_review(request)

        assert self._triage_agent is not None and self._arbiter_agent is not None
        deps = ContractDeps(index=request.index, playbook=request.playbook)
        digest = _contract_digest(request.index)
        trace: list[dict[str, Any]] = []
        usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0, "requests": 0, "tool_calls": 0}

        triage = TriageInfo()
        try:
            triage_result = await self._triage_agent.run(_build_triage_prompt(request, digest))
            output = triage_result.output
            triage = TriageInfo(
                contract_type=output.contract_type,
                parties=list(output.parties),
                missing_clauses=list(output.missing_clauses),
                focus_topics=list(output.focus_topics),
                summary=output.summary,
            )
            _accumulate_usage(usage, triage_result)
            trace.append(
                {
                    "step": "triage",
                    "ok": True,
                    "contract_type": triage.contract_type,
                    "missing_clauses": triage.missing_clauses,
                }
            )
        except Exception as exc:  # noqa: BLE001
            trace.append({"step": "triage", "ok": False, "error": str(exc)})

        async def _run_expert(group_key: str) -> Any:
            agent = self._expert_agents[group_key]
            prompt = _build_expert_prompt(group_key, request, triage, digest)
            return await agent.run(prompt, deps=deps)

        expert_results = await asyncio.gather(
            *(_run_expert(key) for key in EXPERT_GROUPS), return_exceptions=True
        )

        candidates: list[RiskItem] = []
        expert_ok = 0
        for group_key, result in zip(EXPERT_GROUPS.keys(), expert_results, strict=True):
            if isinstance(result, BaseException):
                trace.append({"step": f"expert:{group_key}", "ok": False, "error": str(result)})
                continue
            expert_ok += 1
            _accumulate_usage(usage, result)
            drafts = result.output.risks
            trace.append({"step": f"expert:{group_key}", "ok": True, "candidates": len(drafts)})
            candidates.extend(_draft_to_risk(draft) for draft in drafts)

        if expert_ok == 0:
            errors = "; ".join(
                str(item.get("error")) for item in trace if str(item.get("step", "")).startswith("expert:")
            )
            raise RuntimeError(f"所有专家 Agent 均执行失败: {errors[:800]}")

        summary = triage.summary
        final_risks = candidates
        try:
            arbiter_result = await self._arbiter_agent.run(
                _build_arbiter_prompt(request, triage, candidates)
            )
            _accumulate_usage(usage, arbiter_result)
            output = arbiter_result.output
            if output.summary.strip():
                summary = output.summary.strip()
            final_risks = [_draft_to_risk(draft) for draft in output.risks]
            trace.append({"step": "arbitration", "ok": True, "risks": len(final_risks)})
        except Exception as exc:  # noqa: BLE001
            trace.append({"step": "arbitration", "ok": False, "error": str(exc)})

        return RuntimeOutcome(
            runtime=self.name,
            summary=summary or "内置多专家 Agent 已完成审查，请查看风险清单。",
            risks=final_risks,
            triage=triage,
            usage=dict(usage),
            trace=trace,
            model=self.model_name,
        )
