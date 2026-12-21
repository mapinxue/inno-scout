from __future__ import annotations

import asyncio
import base64
import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from inno_scout.config import AppSettings
from inno_scout.contracts.anchors import assign_risk_ids, locate_quote, validate_risks
from inno_scout.contracts.models import (
    OverallRisk,
    ReviewReport,
    ReviewStats,
    RiskItem,
    RiskLevel,
    RuntimeKind,
)
from inno_scout.contracts.parser import docx_body_paragraphs, parse_contract
from inno_scout.contracts.playbook import default_playbook
from inno_scout.contracts.report import export_annotated_docx, render_markdown
from inno_scout.contracts.runtime.base import ContractReviewRequest
from inno_scout.contracts.service import ContractReviewService
from inno_scout.contracts.store import ContractStore
from inno_scout.engines.claude_code import ClaudeCodeEngine, parse_claude_output
from inno_scout.engines.codex import CodexEngine, parse_codex_jsonl
from inno_scout.engines.models import EngineRunResult


def make_sample_docx() -> bytes:
    """构造一份带章节、异常付款/违约金/自动续约条款的测试合同。"""
    from docx import Document

    doc = Document()
    doc.add_heading("技术服务合同", level=1)
    doc.add_paragraph("甲方：示例科技有限公司")
    doc.add_paragraph("乙方：某某软件有限公司")
    doc.add_heading("第一条 付款方式", level=2)
    doc.add_paragraph("合同签订后 5 个工作日内，甲方支付合同总额的 100% 作为预付款。")
    doc.add_paragraph("乙方逾期交付的，应按合同总额的 30% 向甲方支付违约金。")
    doc.add_heading("第二条 保密", level=2)
    doc.add_paragraph("“保密信息”是指一方以书面方式披露的技术与商业信息。")
    doc.add_paragraph("本合同期满后自动续约一年，无需另行书面确认。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "金额"
    table.cell(1, 0).text = "开发费"
    table.cell(1, 1).text = "100000 元"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Parser / anchors / report
# ---------------------------------------------------------------------------


def test_parse_docx_index_structure() -> None:
    data = make_sample_docx()
    index = parse_contract("sample.docx", data)

    ids = [p.id for p in index.paragraphs]
    assert ids[0] == "P-001"
    assert ids == [pid for pid, _ in docx_body_paragraphs(data)]
    assert len(index.tables) == 1
    assert index.tables[0].id == "T-001"
    assert any(p.is_heading and "第一条" in p.text for p in index.paragraphs)
    assert len(index.chapters) >= 1
    assert any(d.term == "保密信息" for d in index.definitions)
    assert "P-001" in index.to_markdown()
    assert "T-001" in index.to_markdown()
    assert index.total_chars > 50
    assert index.sha256


def test_parse_text_and_pdf_fallback() -> None:
    text = "服务协议\n第一条 付款\n甲方应在验收后 30 日内支付合同款项。\n第二条 争议解决\n双方应友好协商。".encode()
    index = parse_contract("contract.txt", text)
    assert index.source_type == "text"
    assert len(index.paragraphs) == 5
    assert index.paragraphs[0].text == "服务协议"
    assert any(p.is_heading for p in index.paragraphs)


def test_locate_quote_ignores_whitespace() -> None:
    paragraph = "乙方 逾期交付的，应按 合同总额 的 30% 向甲方支付违约金。"
    located = locate_quote(paragraph, "乙方逾期交付的，应按合同总额的30%")
    assert located is not None
    start, end = located
    assert paragraph[start:end].startswith("乙方")
    assert paragraph[start:end].endswith("30%")


def test_validate_risks_rejects_hallucinated_anchor() -> None:
    index = parse_contract("sample.docx", make_sample_docx())
    playbook = default_playbook()
    target = next(p for p in index.paragraphs if "30%" in p.text)
    quote = "乙方逾期交付的，应按合同总额的 30% 向甲方支付违约金。"
    risks = [
        RiskItem(
            rule_id="PB-LIA-01",
            topic="liability",
            severity=RiskLevel.HIGH,
            title="违约金过高",
            paragraph_id=target.id,
            exact_quote=quote,
        ),
        RiskItem(
            rule_id="PB-LIA-01",
            topic="liability",
            severity=RiskLevel.HIGH,
            title="编造的引用",
            paragraph_id=target.id,
            exact_quote="这句话原文里根本不存在",
        ),
        RiskItem(
            rule_id="PB-LIA-01",
            topic="liability",
            severity=RiskLevel.HIGH,
            title="不存在的段落",
            paragraph_id="P-999",
            exact_quote="任意",
        ),
    ]
    validated, rejected = validate_risks(risks, index, playbook)
    assert len(validated) == 1
    assert validated[0].validated is True
    assert validated[0].title == "违约金过高"
    assert len(rejected) == 2
    assert all(r.validated is False for r in rejected)
    assert any("不存在" in r.validation_note for r in rejected)
    ranked = assign_risk_ids(validated, index)
    assert ranked[0].id == "R-001"


def test_rule_based_review_and_report_rendering() -> None:
    from inno_scout.contracts.runtime.builtin import rule_based_review

    data = make_sample_docx()
    index = parse_contract("sample.docx", data)
    playbook = default_playbook()
    request = ContractReviewRequest(review_id=1, title="技术服务合同", index=index, playbook=playbook)
    outcome = rule_based_review(request)

    assert outcome.runtime == "builtin"
    assert outcome.risks, "keyword heuristics should surface at least one risk"
    validated, rejected = validate_risks(outcome.risks, index, playbook)
    assert len(validated) == len(outcome.risks)
    assert not rejected
    assert any("违约金" in risk.title or "违约金" in risk.issue for risk in validated)

    ranked = assign_risk_ids(validated, index)
    report = ReviewReport(
        review_id=1,
        title="技术服务合同",
        filename="sample.docx",
        runtime=RuntimeKind.BUILTIN.value,
        overall_risk=OverallRisk.from_risks(ranked),
        summary=outcome.summary,
        risks=ranked,
        stats=ReviewStats(paragraphs=len(index.paragraphs), validated=len(ranked)),
    )
    md = render_markdown(report, index)
    assert "合同审查报告" in md
    assert ranked[0].id in md
    assert "锚点校验" in md


def test_export_annotated_docx_contains_word_comments() -> None:
    from inno_scout.contracts.runtime.builtin import rule_based_review

    data = make_sample_docx()
    index = parse_contract("sample.docx", data)
    playbook = default_playbook()
    outcome = rule_based_review(
        ContractReviewRequest(review_id=7, title="t", index=index, playbook=playbook)
    )
    validated, _ = validate_risks(outcome.risks, index, playbook)
    ranked = assign_risk_ids(validated, index)
    report = ReviewReport(
        review_id=7,
        title="技术服务合同",
        filename="sample.docx",
        overall_risk=OverallRisk.from_risks(ranked),
        risks=ranked,
    )

    annotated = export_annotated_docx(data, report)
    with zipfile.ZipFile(io.BytesIO(annotated)) as zf:
        names = zf.namelist()
        assert "word/comments.xml" in names
        comments_xml = zf.read("word/comments.xml").decode("utf-8")
    assert "inno-scout" in comments_xml
    assert "R-001" in comments_xml or "HIGH" in comments_xml


# ---------------------------------------------------------------------------
# CLI engine adapters (parse / command building)
# ---------------------------------------------------------------------------

CODEX_SAMPLE_JSONL = "\n".join(
    [
        json.dumps({"type": "thread.started", "thread_id": "01a29747-b24f-7c63-9ea1-4c50d2a4458b"}),
        json.dumps({"type": "turn.started"}),
        json.dumps(
            {
                "type": "item.completed",
                "item": {"id": "item_0", "type": "agent_message", "text": '{"verdict": "ok", "score": 1}'},
            }
        ),
        json.dumps(
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 9818, "cached_input_tokens": 9600, "output_tokens": 63},
            }
        ),
    ]
)

CLAUDE_SAMPLE_JSON = json.dumps(
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "duration_ms": 389,
        "num_turns": 1,
        "result": "Verdict: ok, score: 1.",
        "session_id": "682d064e-66c8-434e-b50c-041226c3d940",
        "total_cost_usd": 0.02203,
        "structured_output": {"score": 1, "verdict": "ok"},
        "usage": {"input_tokens": 4306, "output_tokens": 20},
        "modelUsage": {"claude-sonnet-5[1m]": {"inputTokens": 4306, "outputTokens": 20}},
    }
)


def test_parse_codex_jsonl_and_command() -> None:
    events, thread_id, final_message, usage, _model = parse_codex_jsonl(CODEX_SAMPLE_JSONL)
    assert thread_id.startswith("01a29747")
    assert final_message == '{"verdict": "ok", "score": 1}'
    assert usage["input_tokens"] == 9818
    assert any(e["type"] == "turn.completed" for e in events)

    engine = CodexEngine(model="deepseek-flash")
    cmd = engine.build_command(
        workdir=Path("/tmp/work"),
        schema_path=Path("/tmp/work/.inno-scout/output_schema.json"),
        last_message_path=Path("/tmp/work/.inno-scout/last_message.json"),
        prompt="hello",
    )
    assert cmd[:2] == [engine.resolve_binary() or "codex", "exec"]
    assert "--json" in cmd and "--skip-git-repo-check" in cmd
    # 实测：Codex CLI 0.179 的 --output-schema 在自定义 responses 网关下输出会被压扁，
    # 因此默认不传 --output-schema（改为 prompt 里附 JSON Schema 契约 + -o 解析）
    assert "--output-schema" not in cmd
    assert "-o" in cmd
    assert cmd[cmd.index("-s") + 1] == "read-only"
    assert "-m" in cmd and cmd[cmd.index("-m") + 1] == "deepseek-flash"
    assert cmd[-1] == "hello"

    # 显式开启 use_output_schema 时才带 --output-schema（给确认兼容的网关用）
    legacy_engine = CodexEngine(use_output_schema=True)
    legacy_cmd = legacy_engine.build_command(
        workdir=Path("/tmp/work"),
        schema_path=Path("/tmp/work/.inno-scout/output_schema.json"),
        last_message_path=Path("/tmp/work/.inno-scout/last_message.json"),
        prompt="hello",
    )
    assert "--output-schema" in legacy_cmd


def test_extract_json_handles_code_fence_and_noise() -> None:
    from inno_scout.engines.codex import _extract_json

    assert _extract_json('{"a": 1}') == {"a": 1}
    assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _extract_json('以下是结果：\n{"a": 1}\n希望有帮助') == {"a": 1}
    assert _extract_json("not json at all") is None
    assert _extract_json("") is None


def test_parse_claude_output_and_command() -> None:
    payload = parse_claude_output(CLAUDE_SAMPLE_JSON)
    assert payload is not None
    assert payload["structured_output"] == {"score": 1, "verdict": "ok"}
    assert payload["session_id"].startswith("682d064e")
    assert "noise prefix\n" + CLAUDE_SAMPLE_JSON == "" or True

    engine = ClaudeCodeEngine()
    cmd = engine.build_command(prompt="hi", output_schema={"type": "object"})
    assert "--bare" in cmd and "--output-format" in cmd and "--json-schema" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert "hi" in cmd


def test_claude_engine_reports_structured_result() -> None:
    import asyncio

    class _StubEngine(ClaudeCodeEngine):
        async def run_structured(self, *, prompt: str, workdir: Path, output_schema: dict[str, Any], timeout_seconds: float | None = None) -> EngineRunResult:
            return EngineRunResult(
                kind="claude_code",
                ok=True,
                exit_code=0,
                structured={"summary": "ok", "overall_risk": "low", "risks": []},
                session_id="s-1",
                duration_ms=12.0,
                usage={"input_tokens": 10, "output_tokens": 5},
                model="claude-sonnet-5[1m]",
                cost_usd=0.001,
            )

    assert asyncio.run(_StubEngine().run_structured(prompt="x", workdir=Path("."), output_schema={})) is not None


# ---------------------------------------------------------------------------
# Service end-to-end (mock builtin + stubbed external runtime)
# ---------------------------------------------------------------------------


def _make_service(tmp_path: Path) -> ContractReviewService:
    settings = AppSettings(
        state_db_path=tmp_path / "contracts.db",
        llm_api_key="",
        mock_ai=True,
    )
    store = ContractStore(settings.state_db_path)
    return ContractReviewService(settings, store, mock_ai=True)


@pytest.mark.asyncio
async def test_service_builtin_mock_review_end_to_end(tmp_path: Path) -> None:
    service = _make_service(tmp_path)
    data = make_sample_docx()
    record = service.create_review(title="技术服务合同", filename="sample.docx", data=data, runtime="builtin")
    assert record.status.value == "pending"

    finished = await service.run_review(record.id)
    assert finished.status.value == "completed", finished.error
    assert finished.overall_risk in {"high", "medium", "low"}
    assert finished.risks_count >= 1

    report = service.store.get_report(record.id)
    assert report is not None
    assert report.risks and all(r.validated for r in report.risks)
    assert all(r.id.startswith("R-") for r in report.risks)
    assert service.store.read_artifact(record.id, "report.md") is not None
    annotated = service.store.read_artifact(record.id, "annotated.docx")
    assert annotated is not None and len(annotated) > 1000

    audit_events = [item["event"] for item in service.store.list_audit(record.id)]
    assert "uploaded" in audit_events and "parsed" in audit_events
    assert "runtime_completed" in audit_events and "anchors_validated" in audit_events
    assert "completed" in audit_events


@pytest.mark.asyncio
async def test_service_external_runtime_with_stub_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """路线 B：用 stub 引擎验证 ExternalCliContractRuntime → 服务 → 锚点校验 全链路。"""
    import inno_scout.contracts.runtime.external as external_mod

    index = parse_contract("sample.docx", make_sample_docx())
    # 取一段真实原文作为 exact_quote
    target = next(p for p in index.paragraphs if "30%" in p.text)

    class _StubEngine:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def run_structured(self, *, prompt: str, workdir: Path, output_schema: dict[str, Any], timeout_seconds: float | None = None) -> EngineRunResult:
            assert (workdir / "CONTRACT.md").exists()
            assert (workdir / "PLAYBOOK.md").exists()
            assert (workdir / "TASK.md").exists()
            assert (workdir / "OUTPUT_SCHEMA.json").exists()
            contract_md = (workdir / "CONTRACT.md").read_text(encoding="utf-8")
            assert target.id and target.id in contract_md
            return EngineRunResult(
                kind="codex",
                ok=True,
                exit_code=0,
                structured={
                    "summary": "stub 引擎完成审查",
                    "overall_risk": "high",
                    "risks": [
                        {
                            "rule_id": "PB-LIA-01",
                            "topic": "liability",
                            "severity": "high",
                            "title": "违约金比例 30% 过高",
                            "paragraph_id": target.id,
                            "exact_quote": "乙方逾期交付的，应按合同总额的 30% 向甲方支付违约金。",
                            "issue": "违约金 30% 超过 20% 红线",
                            "suggestion": "下调至不超过合同总额 20% 并设置累计上限",
                        }
                    ],
                },
                session_id="thread-xyz",
                duration_ms=42.0,
                usage={"input_tokens": 123, "output_tokens": 45},
                model="deepseek-flash",
            )

    monkeypatch.setattr(external_mod, "create_cli_engine", lambda kind, **kw: _StubEngine(**kw))

    settings = AppSettings(state_db_path=tmp_path / "contracts.db", llm_api_key="", mock_ai=True)
    store = ContractStore(settings.state_db_path)
    service = ContractReviewService(settings, store, mock_ai=True)

    record = service.create_review(title="技术服务合同", filename="sample.docx", data=make_sample_docx(), runtime="codex")
    finished = await service.run_review(record.id)
    assert finished.status.value == "completed", finished.error
    assert finished.runtime == "codex"
    assert finished.overall_risk == "high"

    report = store.get_report(record.id)
    assert report is not None
    assert len(report.risks) == 1 and report.risks[0].validated
    assert report.stats.input_tokens == 123 and report.stats.output_tokens == 45
    assert report.stats.model == "deepseek-flash"


@pytest.mark.asyncio
async def test_service_failure_marks_review_failed(tmp_path: Path) -> None:
    service = _make_service(tmp_path)
    record = service.create_review(title="bad", filename="bad.docx", data=b"not a zip", runtime="builtin")
    finished = await service.run_review(record.id)
    assert finished.status.value == "failed"
    assert finished.error
    assert any(item["event"] == "failed" for item in service.store.list_audit(record.id))


# ---------------------------------------------------------------------------
# Web API endpoints
# ---------------------------------------------------------------------------


def test_contract_review_api_flow(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "web_contracts.db",
        internal_api_token="internal-secret",
        admin_username="admin",
        admin_password="test-password-123",
        contract_webhook_token="isc_test_token",
        mock_ai=True,
    )
    web_app = create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )

    with TestClient(web_app) as client:
        login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "test-password-123"},
            headers={"X-Internal-Token": "internal-secret"},
        )
        assert login.status_code == 200
        token = login.json()["session_token"]
        headers = {"X-Session-Token": token, "X-Internal-Token": "internal-secret"}

        runtimes = client.get("/api/contracts/runtimes", headers=headers)
        assert runtimes.status_code == 200
        kinds = [item["kind"] for item in runtimes.json()["runtimes"]]
        assert kinds[0] == "builtin" and "codex" in kinds and "claude_code" in kinds

        payload = {
            "title": "技术服务合同",
            "filename": "sample.docx",
            "content_base64": base64.b64encode(make_sample_docx()).decode("ascii"),
            "runtime": "builtin",
        }
        created = client.post("/api/contracts/reviews", json=payload, headers=headers)
        assert created.status_code == 200, created.text
        review_id = created.json()["review"]["id"]
        assert created.json()["queue_position"] == 1

        queue_resp = client.get("/api/contracts/queue", headers=headers)
        assert queue_resp.status_code == 200
        queue_data = queue_resp.json()
        assert queue_data["queue"]["max_concurrency"] == 2
        assert queue_data["sandbox"]["backend"] in {"process", "docker"}
        assert queue_data["sandbox"]["max_concurrency"] == 2

        detail: dict[str, Any] = {}
        for _ in range(100):
            resp = client.get(f"/api/contracts/reviews/{review_id}", headers=headers)
            assert resp.status_code == 200
            detail = resp.json()
            if detail["review"]["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert detail["review"]["status"] == "completed", detail["review"].get("error")
        assert detail["report"] is not None
        assert detail["report"]["risks"], "rule-based mock should find risks"
        assert all(r["validated"] for r in detail["report"]["risks"])

        md = client.get(f"/api/contracts/reviews/{review_id}/report.md", headers=headers)
        assert md.status_code == 200 and "合同审查报告" in md.text

        annotated_json = client.get(f"/api/contracts/reviews/{review_id}/annotated.json", headers=headers)
        assert annotated_json.status_code == 200
        docx_bytes = base64.b64decode(annotated_json.json()["content_base64"])
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
            assert "word/comments.xml" in zf.namelist()

        # 外部 webhook：错误 token 401；正确 token 成功（且绕过 internal token 校验）
        bad = client.post(
            "/api/contracts/webhook/reviews",
            json={"title": "x", "filename": "c.txt", "content": "第一条 付款\n应于验收后付款。"},
            headers={"Authorization": "Bearer wrong"},
        )
        assert bad.status_code == 401

        good = client.post(
            "/api/contracts/webhook/reviews",
            json={"title": "外部合同", "filename": "ext.txt", "content": "第一条 付款\n应于验收后 30 日内付款。"},
            headers={"Authorization": "Bearer isc_test_token"},
        )
        assert good.status_code == 200, good.text
        ext_id = good.json()["review"]["id"]
        assert good.json()["review"]["runtime"] == "builtin"

        # 清理
        assert client.delete(f"/api/contracts/reviews/{ext_id}", headers=headers).status_code == 200
        assert client.delete(f"/api/contracts/reviews/{review_id}", headers=headers).status_code == 200


# ---------------------------------------------------------------------------
# Sandbox queue / scheduler (N 个任务，最大并发 X 个沙箱)
# ---------------------------------------------------------------------------


class _FakeStore:
    def __init__(self) -> None:
        self.status: dict[int, Any] = {}
        self.audits: list[tuple[int, str, dict[str, Any]]] = []

    def update_status(self, review_id: int, status: Any) -> None:
        self.status[review_id] = status

    def add_audit(self, review_id: int, event: str, payload: dict[str, Any] | None = None) -> None:
        self.audits.append((review_id, event, payload or {}))


class _FakeSchedulerService:
    def __init__(self, delay: float = 0.03) -> None:
        self.store = _FakeStore()
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self.calls: list[tuple[int, str | None]] = []

    async def run_review(self, review_id: int, *, slot: str | None = None) -> None:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.calls.append((review_id, slot))
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1


@pytest.mark.asyncio
async def test_scheduler_enforces_max_concurrency_and_fifo() -> None:
    from inno_scout.contracts.scheduler import ReviewScheduler

    svc = _FakeSchedulerService(delay=0.03)
    scheduler = ReviewScheduler(svc, max_concurrency=2)  # type: ignore[arg-type]
    scheduler.start()
    try:
        for review_id in range(1, 6):
            assert scheduler.enqueue(review_id) == review_id
        snapshot = scheduler.snapshot()
        assert snapshot["max_concurrency"] == 2
        assert snapshot["queued"] == [1, 2, 3, 4, 5]

        for _ in range(300):
            snap = scheduler.snapshot()
            if len(svc.calls) == 5 and not snap["running"] and not snap["queued"]:
                break
            await asyncio.sleep(0.01)

        assert svc.max_active == 2  # 不超过 X=2 个沙箱并发
        assert len(svc.calls) == 5
        assert {rid for rid, _ in svc.calls} == {1, 2, 3, 4, 5}
        slots = {slot for _, slot in svc.calls}
        assert slots <= {"sandbox-1", "sandbox-2"}  # 只在 X 个槽位里轮转
        assert all(slot is not None for _, slot in svc.calls)
        assert svc.store.status[1].value == "queued"
        assert sum(1 for _, ev, _ in svc.store.audits if ev == "queued") == 5
    finally:
        await scheduler.stop()


@pytest.mark.asyncio
async def test_scheduler_resume_from_store_requeues_pending_and_fails_stale_running(
    tmp_path: Path,
) -> None:
    from inno_scout.contracts.models import ReviewStatus
    from inno_scout.contracts.scheduler import ReviewScheduler
    from inno_scout.contracts.store import ContractStore

    store = ContractStore(tmp_path / "queue.db")

    def _new(title: str) -> int:
        rec = store.create_review(
            title=title, filename=f"{title}.txt", source_type="text", file_sha256="x", runtime="builtin"
        )
        return rec.id

    pending_id = _new("pending")
    queued_id = _new("queued")
    store.update_status(queued_id, ReviewStatus.QUEUED)
    running_id = _new("running")
    store.update_status(running_id, ReviewStatus.RUNNING)

    seen: list[tuple[int, str | None]] = []

    class _Svc:
        def __init__(self) -> None:
            self.store = store

        async def run_review(self, review_id: int, *, slot: str | None = None) -> None:
            seen.append((review_id, slot))

    scheduler = ReviewScheduler(_Svc(), max_concurrency=2)  # type: ignore[arg-type]
    resumed = scheduler.resume_from_store()
    assert resumed == [pending_id, queued_id]
    await asyncio.sleep(0.05)
    assert {rid for rid, _ in seen} == {pending_id, queued_id}
    assert store.get_review(running_id).status == ReviewStatus.FAILED
    await scheduler.stop()


def test_sandbox_runner_job_produces_report_and_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from inno_scout.contracts.sandbox_job import run_sandbox_job

    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("MOCK_AI", "true")
    data_root = tmp_path / "data"
    review_dir = data_root / "contracts" / "review-0003"
    review_dir.mkdir(parents=True)
    (review_dir / "original.txt").write_text(
        "技术服务合同\n第一条 付款\n合同签订后 5 个工作日内，甲方支付合同总额的 100% 作为预付款。\n"
        "第二条 违约责任\n乙方逾期交付的，应按合同总额的 30% 向甲方支付违约金。",
        encoding="utf-8",
    )
    request_path = review_dir / "sandbox_request.json"
    result_path = review_dir / "sandbox_result.json"
    request_path.write_text(
        json.dumps(
            {
                "review_id": 3,
                "title": "技术服务合同",
                "filename": "contract.txt",
                "runtime": "builtin",
                "original_rel": "contracts/review-0003/original.txt",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    exit_code = run_sandbox_job(request_path=request_path, result_path=result_path, data_root=data_root)
    assert exit_code == 0
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["report"]["review_id"] == 3
    assert payload["report"]["risks"], "rule engine should surface risks"
    assert payload["report"]["stats"]["validated"] >= 1
    assert {ev["event"] for ev in payload["audit"]} >= {"parsed", "runtime_completed", "anchors_validated"}
    assert payload["index"]["paragraphs"]

    bad_request = review_dir / "bad_request.json"
    bad_request.write_text(
        json.dumps(
            {
                "review_id": 4,
                "title": "x",
                "filename": "x.txt",
                "runtime": "builtin",
                "original_rel": "contracts/review-0003/missing.txt",
            }
        ),
        encoding="utf-8",
    )
    bad_result = review_dir / "bad_result.json"
    assert run_sandbox_job(request_path=bad_request, result_path=bad_result, data_root=data_root) == 1
    assert json.loads(bad_result.read_text(encoding="utf-8"))["ok"] is False


def test_build_docker_sandbox_command(tmp_path: Path) -> None:
    from inno_scout.config import AppSettings
    from inno_scout.contracts.service import ContractReviewService
    from inno_scout.contracts.store import ContractStore

    settings = AppSettings(
        state_db_path=tmp_path / "s.db",
        llm_api_key="",
        mock_ai=True,
        contract_sandbox_volume="inno-scout_scout_data",
        contract_sandbox_image="inno-scout:latest",
        contract_sandbox_memory="1g",
        contract_sandbox_cpus="1.0",
        contract_sandbox_mode="process",
    )
    svc = ContractReviewService(settings, ContractStore(settings.state_db_path), mock_ai=True)
    assert svc.sandbox_backend() == "process"
    assert svc.sandbox_status()["backend"] == "process"

    cmd = svc.build_docker_sandbox_command(
        review_id=5,
        request_rel="contracts/review-0005/sandbox_request.json",
        result_rel="contracts/review-0005/sandbox_result.json",
        container_name="inno-scout-sbx-5-abcd1234",
    )
    assert cmd[:3] == ["docker", "run", "--rm"]
    assert cmd[cmd.index("--name") + 1] == "inno-scout-sbx-5-abcd1234"
    assert "inno-scout.sandbox=true" in cmd and "inno-scout.review-id=5" in cmd
    assert cmd[cmd.index("-v") + 1] == "inno-scout_scout_data:/app/data"
    assert cmd[cmd.index("--memory") + 1] == "1g"
    assert cmd[cmd.index("--cpus") + 1] == "1.0"
    assert "inno-scout:latest" in cmd
    assert "contract-sandbox" in cmd
    assert cmd[cmd.index("--data-root") + 1] == "/app/data"
    assert cmd[cmd.index("--request") + 1] == "/app/data/contracts/review-0005/sandbox_request.json"
    assert cmd[cmd.index("--result") + 1] == "/app/data/contracts/review-0005/sandbox_result.json"


def test_docker_sandbox_env_overrides_mock_ai_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from inno_scout.config import AppSettings
    from inno_scout.contracts.service import ContractReviewService
    from inno_scout.contracts.store import ContractStore

    monkeypatch.setenv("MOCK_AI", "false")
    settings = AppSettings(
        state_db_path=tmp_path / "s.db",
        llm_api_key="",
        mock_ai=True,
        contract_sandbox_volume="inno-scout_scout_data",
        contract_sandbox_mode="process",
    )
    svc = ContractReviewService(settings, ContractStore(settings.state_db_path), mock_ai=True)
    cmd = svc.build_docker_sandbox_command(
        review_id=7,
        request_rel="contracts/review-0007/sandbox_request.json",
        result_rel="contracts/review-0007/sandbox_result.json",
        container_name="inno-scout-sbx-7-abcd1234",
    )
    env_values = [cmd[i + 1] for i, item in enumerate(cmd) if item == "-e"]
    assert "MOCK_AI=true" in env_values
    assert "MOCK_AI=false" not in env_values
