from __future__ import annotations

import base64
import io
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from inno_scout.config import AppSettings, PatrolConfig, PatrolDefaults, ServiceTarget
from inno_scout.contracts.models import RuntimeKind
from inno_scout.contracts.parser import parse_contract
from inno_scout.contracts.pipeline import compute_review
from inno_scout.contracts.playbook import default_playbook
from inno_scout.contracts.runtime.base import ContractReviewRequest
from inno_scout.contracts.service import ContractReviewService
from inno_scout.contracts.store import ContractStore
from inno_scout.knowledge import KnowledgeExtractor, KnowledgeStore
from inno_scout.knowledge.extractor import deterministic_markdown
from inno_scout.knowledge.store import split_frontmatter
from inno_scout.models import Observation
from inno_scout.projects.store import ProjectStore


def make_docx_bytes() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("运维手册", level=1)
    doc.add_paragraph("生产服务器 10.0.0.8 运行 order-api，重启命令 systemctl restart order-api。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "服务"
    table.cell(0, 1).text = "负责人"
    table.cell(1, 0).text = "order-api"
    table.cell(1, 1).text = "sre-team"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# KnowledgeStore: folders & traversal guard
# ---------------------------------------------------------------------------


def test_folder_crud_and_path_traversal_guard(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    assert store.root_dir.is_dir()

    store.create_folder("ops")
    store.create_folder("ops/servers")
    store.create_folder("empty-folder")
    # 幂等创建已存在文件夹
    store.create_folder("ops/servers")

    tree = store.list_tree()
    assert [node.name for node in tree] == ["empty-folder", "ops"]  # 文件夹优先 + 字母排序
    assert tree[0].kind == "folder" and tree[0].children == []
    ops = tree[1]
    assert [child.path for child in ops.children] == ["ops/servers"]

    renamed = store.rename_folder("ops/servers", "ops/hosts")
    assert renamed.path == "ops/hosts"
    assert not (store.root_dir / "ops/servers").exists()
    assert (store.root_dir / "ops/hosts").is_dir()

    # 非空文件夹不可直接删除
    store.save_note("ops/hosts/prod.md", "# prod\n")
    with pytest.raises(ValueError):
        store.delete_folder("ops/hosts")
    store.delete_folder("ops/hosts", recursive=True)
    assert not (store.root_dir / "ops/hosts").exists()

    # 空文件夹可删除
    store.delete_folder("empty-folder")
    assert not (store.root_dir / "empty-folder").exists()
    with pytest.raises(FileNotFoundError):
        store.delete_folder("empty-folder")

    # 严格路径穿越 / 隐藏路径防护
    for bad in [
        "../evil",
        "ops/../../etc",
        "/etc/passwd",
        "ops\\servers",
        ".git",
        "ops/.env",
        "a/../b",
        "a\x00b",
        "",
        "   ",
    ]:
        with pytest.raises(ValueError):
            store.create_folder(bad)
    with pytest.raises(ValueError):
        store.rename_folder("ops", "../outside")
    with pytest.raises(ValueError):
        store.delete_folder("../outside")


# ---------------------------------------------------------------------------
# KnowledgeStore: notes & frontmatter
# ---------------------------------------------------------------------------


def test_note_crud_frontmatter_and_move(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.create_folder("ops/servers")

    content = (
        "---\n"
        "title: 生产服务器清单\n"
        "summary: 订单服务部署在 10.0.0.8\n"
        "tags: [ops, servers]\n"
        "source_filename: servers.docx\n"
        "ai_extracted: true\n"
        "updated_at: 2026-01-01T00:00:00+00:00\n"
        "---\n\n"
        "## 摘要\n\n生产服务器 10.0.0.8 运行 order-api。\n"
    )
    created = store.save_note("ops/servers/prod", content)
    assert created.path == "ops/servers/prod.md"
    assert created.folder == "ops/servers"
    assert created.name == "prod.md"
    assert created.title == "生产服务器清单"
    assert created.summary == "订单服务部署在 10.0.0.8"
    assert created.tags == ["ops", "servers"]
    assert created.source_filename == "servers.docx"
    assert created.ai_extracted is True
    assert created.updated_at == "2026-01-01T00:00:00+00:00"
    assert "---" not in created.body
    assert "生产服务器 10.0.0.8" in created.body
    assert created.size_bytes == len(content.encode("utf-8"))

    # 无 frontmatter 的普通 Markdown 也能干净读取
    plain = store.save_note("ops/plain.md", "# 纯文本笔记\n\n没有 frontmatter。")
    assert plain.title == "plain"
    assert plain.summary == ""
    assert plain.tags == []
    assert plain.ai_extracted is False
    assert plain.body == "# 纯文本笔记\n\n没有 frontmatter。"

    # 更新内容
    updated = store.save_note("ops/plain.md", "# 更新后的笔记\n")
    assert "更新后" in updated.content

    # 重命名 / 移动
    moved = store.save_note("ops/plain.md", "# 移动后的笔记\n", new_path="ops/servers/moved.md")
    assert moved.path == "ops/servers/moved.md"
    assert moved.folder == "ops/servers"
    assert not (store.root_dir / "ops/plain.md").exists()
    assert store.get_note("ops/servers/moved.md").content == "# 移动后的笔记\n"

    # 目录树：文件夹在前，文件在后
    tree = store.list_tree()
    assert tree[0].kind == "folder"
    ops = next(n for n in tree if n.path == "ops")
    servers = next(n for n in ops.children if n.path == "ops/servers")
    files = [c for c in servers.children if c.kind == "file"]
    assert len(files) == 2
    assert files[0].name == "moved.md"
    prod_node = next(c for c in files if c.path == "ops/servers/prod.md")
    assert prod_node.title == "生产服务器清单"
    assert prod_node.tags == ["ops", "servers"]
    assert prod_node.ai_extracted is True

    # 删除
    store.delete_note("ops/servers/moved.md")
    with pytest.raises(FileNotFoundError):
        store.get_note("ops/servers/moved.md")
    with pytest.raises(FileNotFoundError):
        store.delete_note("ops/servers/missing.md")
    with pytest.raises(ValueError):
        store.get_note("../secret.md")
    with pytest.raises(ValueError):
        store.save_note("ops/.hidden.md", "x")


# ---------------------------------------------------------------------------
# KnowledgeExtractor: materials -> AI-ready Markdown
# ---------------------------------------------------------------------------


async def test_extractor_plain_text_md_and_docx(tmp_path: Path) -> None:
    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)

    slug, markdown = await extractor.extract_to_markdown(
        "ops-guide.txt",
        raw_text=(
            "生产服务器 10.0.0.8 运行 order-api。\n"
            "- 重启命令：systemctl restart order-api\n"
            "- 日志路径：/var/log/order-api.log\n"
            "红线：禁止直接修改生产数据库。\n"
        ),
        hint="ops 服务器",
    )
    assert slug == "ops-guide.md"
    meta, body = split_frontmatter(markdown)
    assert meta["title"] == "ops-guide"
    assert meta["source_filename"] == "ops-guide.txt"
    assert meta["ai_extracted"] is False
    assert meta["tags"] == ["ops", "服务器"]
    assert meta["updated_at"]
    assert "## 摘要" in body
    assert "## 关键要点" in body
    assert "## 结构化正文" in body
    assert "systemctl restart order-api" in body

    # 上传原始 .md 字节流
    md_bytes = "# 已有笔记\n\n核心要点：保留原文。".encode()
    slug_md, md_out = await extractor.extract_to_markdown("existing.md", raw_bytes=md_bytes)
    assert slug_md == "existing.md"
    assert "保留原文" in md_out
    assert split_frontmatter(md_out)[0]["source_filename"] == "existing.md"

    # 上传 .docx 二进制（段落 + 表格）
    slug_docx, docx_out = await extractor.extract_to_markdown(
        "服务器手册.docx", raw_bytes=make_docx_bytes(), use_ai=False
    )
    assert slug_docx == "服务器手册.md"
    assert "10.0.0.8" in docx_out
    assert "order-api" in docx_out
    assert "sre-team" in docx_out  # 表格单元格也被提取
    assert split_frontmatter(docx_out)[0]["source_filename"] == "服务器手册.docx"

    # 空内容报错
    with pytest.raises(ValueError):
        await extractor.extract_to_markdown("empty.txt", raw_text="   ")


class _FakeAgent:
    def __init__(self, output: str | None = None, error: Exception | None = None) -> None:
        self.output = output
        self.error = error
        self.prompts: list[str] = []

    async def run(self, prompt: str) -> Any:
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error

        class _Result:
            output = self.output

        return _Result()


async def test_extractor_ai_distill_and_fallback() -> None:
    settings = AppSettings(llm_api_key="sk-test", mock_ai=False)
    extractor = KnowledgeExtractor(settings, mock_ai=False)
    fake = _FakeAgent(
        output=(
            "```markdown\n"
            "---\n"
            "title: 生产服务器运维手册\n"
            "summary: 订单服务部署说明\n"
            "tags: [ops, runbook]\n"
            "---\n\n"
            "## 核心摘要\n\norder-api 部署在 10.0.0.8。\n\n"
            "## AI 执行指引\n\n重启前先确认无进行中的订单任务。\n"
            "```"
        )
    )
    extractor._agent = fake

    slug, markdown = await extractor.extract_to_markdown(
        "servers.txt", raw_text="order-api 部署在 10.0.0.8", hint="运维"
    )
    assert slug == "servers.md"
    meta, body = split_frontmatter(markdown)
    assert meta["title"] == "生产服务器运维手册"
    assert meta["ai_extracted"] is True
    assert meta["source_filename"] == "servers.txt"
    assert meta["tags"] == ["ops", "runbook"]
    assert meta["updated_at"]
    assert "## 核心摘要" in body and "AI 执行指引" in body
    assert "```" not in markdown
    assert "order-api" in fake.prompts[0]

    # LLM 调用失败 -> 优雅降级到确定性提取
    extractor._agent = _FakeAgent(error=RuntimeError("network down"))
    _, fallback = await extractor.extract_to_markdown(
        "servers.txt", raw_text="order-api 部署在 10.0.0.8。\n红线：先备份。"
    )
    meta_fb, body_fb = split_frontmatter(fallback)
    assert meta_fb["ai_extracted"] is False
    assert "## 结构化正文" in body_fb
    assert "先备份" in body_fb

    # refine_markdown：AI 重新蒸馏并保留既有元数据
    extractor._agent = _FakeAgent(
        output="---\ntitle: 优化后的标题\ntags: [ops]\n---\n\n## 核心摘要\n\n优化后的正文。\n"
    )
    refined = await extractor.refine_markdown(
        markdown, hint="补充执行指引", filename="servers.txt"
    )
    refined_meta, refined_body = split_frontmatter(refined)
    assert refined_meta["title"] == "优化后的标题"
    assert refined_meta["ai_extracted"] is True
    assert refined_meta["source_filename"] == "servers.txt"
    assert "优化后的正文" in refined_body

    # refine 失败时返回原文
    extractor._agent = _FakeAgent(error=RuntimeError("boom"))
    assert await extractor.refine_markdown(markdown) == markdown


def test_deterministic_markdown_helper() -> None:
    md = deterministic_markdown(
        "第一条 付款\n- 预付款不超过 30%\n- 尾款不低于 10%",
        filename="contract-template.txt",
    )
    meta, body = split_frontmatter(md)
    assert meta["title"] == "contract-template"
    assert "## 摘要" in body
    assert "预付款不超过 30%" in body


# ---------------------------------------------------------------------------
# resolve_mounts
# ---------------------------------------------------------------------------


def test_resolve_mounts_folder_file_dedup_and_missing(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.save_note("docs/a.md", "---\ntitle: A\n---\n\nA 内容")
    store.save_note("docs/sub/b.md", "B 内容")
    store.save_note("c.md", "C 内容")
    store.save_note("other/d.md", "D 内容")
    store.create_folder("empty")

    summary = store.resolve_mounts(["docs", "docs/a.md", "missing/path", "c.md", "../evil", ""])
    assert summary.files == ["docs/a.md", "docs/sub/b.md", "c.md"]
    assert summary.file_count == 3
    assert summary.mounts == ["docs", "docs/a.md", "c.md"]
    assert summary.context_markdown.count("### [Knowledge: docs/a.md]") == 1
    assert "### [Knowledge: docs/sub/b.md]" in summary.context_markdown
    assert "### [Knowledge: c.md]" in summary.context_markdown
    assert "A 内容" in summary.context_markdown and "C 内容" in summary.context_markdown
    assert "D 内容" not in summary.context_markdown
    assert summary.total_chars == len(summary.context_markdown)

    # 单个文件挂载（未带 .md 后缀也容忍）
    single = store.resolve_mounts(["c"])
    assert single.files == ["c.md"]
    assert single.file_count == 1

    # 空文件夹 / 全部缺失 -> 优雅返回空摘要
    empty = store.resolve_mounts(["empty", "nope"])
    assert empty.file_count == 0
    assert empty.context_markdown == ""
    assert store.resolve_mounts([]).file_count == 0

    # max_chars 截断
    limited = store.resolve_mounts(["docs", "c.md"], max_chars=60)
    assert limited.total_chars <= 60
    assert limited.context_markdown.startswith("### [Knowledge: docs/a.md]")
    assert limited.file_count >= 1


# ---------------------------------------------------------------------------
# ProjectStore / ContractStore migrations
# ---------------------------------------------------------------------------


def test_sqlite_migrations_add_knowledge_mounts_columns(tmp_path: Path) -> None:
    projects_db = tmp_path / "old_projects.db"
    with sqlite3.connect(projects_db) as conn:
        conn.execute(
            """
            CREATE TABLE projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'ops_patrol',
                goal TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                intake_questions_json TEXT NOT NULL DEFAULT '[]',
                intake_answers_json TEXT NOT NULL DEFAULT '{}',
                plan_json TEXT,
                notification_json TEXT NOT NULL DEFAULT '{}',
                runner_id INTEGER,
                last_run_at TEXT,
                next_run_at TEXT,
                last_severity TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    project_store = ProjectStore(projects_db)
    cols = {
        row[1]
        for row in sqlite3.connect(projects_db).execute("PRAGMA table_info(projects)").fetchall()
    }
    assert "knowledge_mounts_json" in cols
    created = project_store.create(name="迁移项目", knowledge_mounts=["ops", "ops"])
    assert created.knowledge_mounts == ["ops"]
    updated = project_store.update_project(created.id, knowledge_mounts=["docs/a.md"])
    assert updated is not None and updated.knowledge_mounts == ["docs/a.md"]

    contracts_db = tmp_path / "old_contracts.db"
    with sqlite3.connect(contracts_db) as conn:
        conn.execute(
            """
            CREATE TABLE contract_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER,
                title TEXT NOT NULL,
                filename TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'docx',
                file_sha256 TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                runtime TEXT NOT NULL DEFAULT 'builtin',
                overall_risk TEXT,
                summary TEXT NOT NULL DEFAULT '',
                risks_count INTEGER NOT NULL DEFAULT 0,
                high_count INTEGER NOT NULL DEFAULT 0,
                medium_count INTEGER NOT NULL DEFAULT 0,
                low_count INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                callback_url TEXT NOT NULL DEFAULT '',
                duration_ms REAL NOT NULL DEFAULT 0,
                cost_usd REAL,
                report_json TEXT,
                created_at TEXT NOT NULL,
                completed_at TEXT
            )
            """
        )
    contract_store = ContractStore(contracts_db)
    cols = {
        row[1]
        for row in sqlite3.connect(contracts_db)
        .execute("PRAGMA table_info(contract_reviews)")
        .fetchall()
    }
    assert "knowledge_mounts_json" in cols
    record = contract_store.create_review(
        title="迁移审查",
        filename="c.txt",
        source_type="text",
        file_sha256="x",
        runtime="builtin",
        knowledge_mounts=["templates/nda.md"],
    )
    assert record.knowledge_mounts == ["templates/nda.md"]


# ---------------------------------------------------------------------------
# Contract review: knowledge context injection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_compute_review_injects_knowledge_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import inno_scout.contracts.pipeline as pipeline_mod
    from inno_scout.contracts.runtime.base import RuntimeOutcome

    captured: dict[str, Any] = {}

    class _CapturingRuntime:
        name = "stub"

        async def review(self, request: ContractReviewRequest) -> RuntimeOutcome:
            captured["request"] = request
            return RuntimeOutcome(runtime="stub", summary="done", model="stub")

    monkeypatch.setattr(pipeline_mod, "build_runtime", lambda *a, **kw: _CapturingRuntime())
    settings = AppSettings(state_db_path=tmp_path / "x.db", mock_ai=True)
    original = "技术服务合同\n第一条 付款\n验收后 30 日内付款。".encode()
    knowledge = "### [Knowledge: templates/nda.md]\n红线：付款前必须验收。"
    comp = await compute_review(
        settings,
        review_id=1,
        title="测试合同",
        filename="c.txt",
        original=original,
        runtime="builtin",
        mock_ai=True,
        knowledge_context=knowledge,
    )
    request = captured["request"]
    assert request.knowledge_context == knowledge
    assert any(
        ev["event"] == "knowledge_mounted" and ev["payload"]["chars"] == len(knowledge)
        for ev in comp.audit
    )

    # 无知识挂载时不产生 knowledge_mounted 审计事件
    await compute_review(
        settings,
        review_id=2,
        title="测试合同",
        filename="c.txt",
        original=original,
        runtime="builtin",
        mock_ai=True,
    )
    assert captured["request"].knowledge_context == ""


@pytest.mark.asyncio
async def test_service_contract_review_with_knowledge_mounts(tmp_path: Path) -> None:
    settings = AppSettings(state_db_path=tmp_path / "contracts.db", llm_api_key="", mock_ai=True)
    store = ContractStore(settings.state_db_path)
    knowledge = KnowledgeStore(settings.state_db_path.parent / "knowledge")
    knowledge.save_note(
        "contracts/redlines/nda.md",
        "---\ntitle: NDA 红线\n---\n\n红线：保密期限不得超过 5 年。",
    )
    service = ContractReviewService(settings, store, mock_ai=True)

    record = service.create_review(
        title="技术服务合同",
        filename="sample.txt",
        data="技术服务合同\n第一条 付款\n验收后 30 日内付款。\n第二条 保密\n保密期限为 10 年。".encode(),
        runtime=RuntimeKind.BUILTIN.value,
        knowledge_mounts=["contracts/redlines", "missing/path"],
    )
    assert record.knowledge_mounts == ["contracts/redlines", "missing/path"]

    finished = await service.run_review(record.id)
    assert finished.status.value == "completed", finished.error
    events = service.store.list_audit(record.id)
    knowledge_events = [item for item in events if item["event"] == "knowledge_mounted"]
    assert len(knowledge_events) == 1
    assert knowledge_events[0]["payload"]["chars"] > 0

    # 外部 CLI 提示词也包含挂载知识
    from inno_scout.contracts.runtime.external import build_inline_prompt, build_task_brief

    index = parse_contract("sample.txt", "第一条 付款\n验收后付款。".encode())
    req = ContractReviewRequest(
        review_id=1,
        title="t",
        index=index,
        playbook=default_playbook(),
        knowledge_context="### [Knowledge: contracts/redlines/nda.md]\n红线：保密期限不得超过 5 年。",
    )
    assert "KNOWLEDGE" in build_inline_prompt(req)
    assert "保密期限不得超过 5 年" in build_inline_prompt(req)
    assert "KNOWLEDGE.md" in build_task_brief(req)


# ---------------------------------------------------------------------------
# Patrol runner knowledge context
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_patrol_runner_passes_knowledge_context_to_analyzer(tmp_path: Path) -> None:
    from inno_scout.analyzer.mock import MockAnalyzer
    from inno_scout.runner import PatrolRunner
    from inno_scout.state.store import StateStore

    class _RecordingAnalyzer(MockAnalyzer):
        def __init__(self) -> None:
            self.contexts: list[str] = []

        async def analyze(self, patrol_name: str, observations: list[Observation], *, extra_context: str = "") -> Any:
            self.contexts.append(extra_context)
            return await super().analyze(patrol_name, observations, extra_context=extra_context)

    analyzer = _RecordingAnalyzer()
    runner = PatrolRunner(
        collectors=[],
        analyzer=analyzer,
        state_store=StateStore(tmp_path / "state.db"),
        notifiers=[],
    )
    config = PatrolConfig(
        patrol_name="p",
        defaults=PatrolDefaults(),
        services=[ServiceTarget(name="svc", base_url="https://example.com")],
    )
    await runner.run_once(config, extra_context="### [Knowledge: ops/prod.md]\n服务器 10.0.0.8")
    assert analyzer.contexts == ["### [Knowledge: ops/prod.md]\n服务器 10.0.0.8"]
    await runner.run_once(config)
    assert analyzer.contexts[-1] == ""


# ---------------------------------------------------------------------------
# Web API: /api/knowledge/* + project & contract knowledge mounts
# ---------------------------------------------------------------------------


def _make_app(tmp_path: Path) -> Any:
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "web_knowledge.db",
        internal_api_token="",
        admin_username="admin",
        admin_password="pw",
        mock_ai=True,
    )
    return create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )


def _login(client: Any) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    assert resp.status_code == 200
    return {"X-Session-Token": resp.json()["session_token"]}


def test_knowledge_api_endpoints(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        # 未登录必须被拦截
        assert client.get("/api/knowledge/tree").status_code == 401
        headers = _login(client)

        # 文件夹 CRUD
        resp = client.post("/api/knowledge/folders", json={"path": "ops/servers"}, headers=headers)
        assert resp.status_code == 200
        assert resp.json()["folder"]["path"] == "ops/servers"
        assert client.post("/api/knowledge/folders", json={"path": "../evil"}, headers=headers).status_code == 400

        tree = client.get("/api/knowledge/tree", headers=headers)
        assert tree.status_code == 200
        data = tree.json()
        assert data["total_folders"] == 2
        assert data["total_files"] == 0
        assert [n["name"] for n in data["tree"]] == ["ops"]

        # 笔记创建 / 读取 / 重命名
        note_content = "---\ntitle: 生产服务器\nsummary: 订单服务\n---\n\n# 生产服务器\n\n10.0.0.8"
        saved = client.put(
            "/api/knowledge/notes",
            json={"path": "ops/servers/prod", "content": note_content},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        note = saved.json()["note"]
        assert note["path"] == "ops/servers/prod.md"
        assert note["title"] == "生产服务器"
        assert note["folder"] == "ops/servers"
        assert "10.0.0.8" in note["body"]

        fetched = client.get("/api/knowledge/notes", params={"path": "ops/servers/prod.md"}, headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["note"]["content"] == note_content

        moved = client.put(
            "/api/knowledge/notes",
            json={"path": "ops/servers/prod.md", "content": note_content + "\n", "new_path": "ops/servers/prod-v2.md"},
            headers=headers,
        )
        assert moved.status_code == 200
        assert moved.json()["note"]["path"] == "ops/servers/prod-v2.md"
        assert client.get("/api/knowledge/notes", params={"path": "ops/servers/prod.md"}, headers=headers).status_code == 404

        # 材料提取（docx binary via content_base64 + raw_text 文本）
        extract_docx = client.post(
            "/api/knowledge/extract",
            json={
                "filename": "服务器手册.docx",
                "content_base64": base64.b64encode(make_docx_bytes()).decode("ascii"),
                "folder": "ops/docs",
                "hint": "运维",
                "use_ai": False,
                "target_name": "server-manual",
            },
            headers=headers,
        )
        assert extract_docx.status_code == 200, extract_docx.text
        docx_note = extract_docx.json()["note"]
        assert docx_note["path"] == "ops/docs/server-manual.md"
        assert docx_note["source_filename"] == "服务器手册.docx"
        assert docx_note["ai_extracted"] is False
        assert "## 摘要" in docx_note["body"]
        assert "10.0.0.8" in docx_note["body"]

        extract_text = client.post(
            "/api/knowledge/extract",
            json={
                "filename": "runbook.txt",
                "raw_text": "重启命令：systemctl restart order-api",
                "folder": "ops/docs",
                "use_ai": False,
            },
            headers=headers,
        )
        assert extract_text.status_code == 200, extract_text.text
        assert extract_text.json()["note"]["path"] == "ops/docs/runbook.md"

        # 重新蒸馏（mock AI 下返回原文）
        refine = client.post(
            "/api/knowledge/refine",
            json={"path": "ops/docs/runbook.md", "hint": "补充结构"},
            headers=headers,
        )
        assert refine.status_code == 200
        assert refine.json()["note"]["path"] == "ops/docs/runbook.md"

        # 预览挂载上下文
        preview = client.post(
            "/api/knowledge/preview-context",
            json={"mounts": ["ops/docs", "ops/servers/prod-v2.md", "missing"]},
            headers=headers,
        )
        assert preview.status_code == 200, preview.text
        summary = preview.json()
        assert summary["file_count"] == 3
        assert "### [Knowledge: ops/docs/server-manual.md]" in summary["context_markdown"]
        assert summary["total_chars"] == len(summary["context_markdown"])

        tree_after = client.get("/api/knowledge/tree", headers=headers).json()
        assert tree_after["total_files"] == 3

        # 删除：非空文件夹需 recursive
        assert client.delete("/api/knowledge/folders", params={"path": "ops"}, headers=headers).status_code == 400
        assert (
            client.delete(
                "/api/knowledge/notes", params={"path": "ops/docs/runbook.md"}, headers=headers
            ).status_code
            == 200
        )
        assert client.delete("/api/knowledge/notes", params={"path": "ops/docs/runbook.md"}, headers=headers).status_code == 404
        assert (
            client.delete(
                "/api/knowledge/folders", params={"path": "ops", "recursive": "true"}, headers=headers
            ).status_code
            == 200
        )
        assert client.get("/api/knowledge/tree", headers=headers).json()["total_folders"] == 0


def test_project_and_contract_api_with_knowledge_mounts(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    runtime = app.state.runtime
    with TestClient(app) as client:
        headers = _login(client)

        # 准备知识库笔记
        client.put(
            "/api/knowledge/notes",
            json={
                "path": "ops/servers/prod.md",
                "content": "---\ntitle: 生产服务器\n---\n\n订单服务部署在 10.0.0.8，重启前先确认无进行中订单。",
            },
            headers=headers,
        )
        client.put(
            "/api/knowledge/notes",
            json={
                "path": "contracts/templates/nda.md",
                "content": "---\ntitle: NDA 模板红线\n---\n\n保密期限不得超过 5 年。",
            },
            headers=headers,
        )

        # --- 项目创建时携带 knowledge_mounts ---
        created = client.post(
            "/api/projects",
            json={
                "name": "订单服务值守",
                "role": "ops_patrol",
                "goal": "监控订单服务",
                "knowledge_mounts": ["ops/servers/prod.md"],
            },
            headers=headers,
        )
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        assert project["knowledge_mounts"] == ["ops/servers/prod.md"]
        pid = project["id"]

        # 项目更新接口支持更新 knowledge_mounts
        patched = client.put(
            f"/api/projects/{pid}",
            json={"knowledge_mounts": ["ops/servers/prod.md", "ops"]},
            headers=headers,
        )
        assert patched.status_code == 200
        assert patched.json()["project"]["knowledge_mounts"] == ["ops/servers/prod.md", "ops"]

        # 规划生成时把挂载知识注入 planner
        captured: dict[str, str] = {}
        original_plan = runtime.planner.generate_plan

        async def _capture_plan(project_obj: Any, answers: dict[str, Any], *, knowledge_context: str = "") -> Any:
            captured["knowledge_context"] = knowledge_context
            return await original_plan(project_obj, answers, knowledge_context=knowledge_context)

        original_intake = runtime.planner.generate_intake_questions

        async def _capture_intake(project_obj: Any, goal: str, *, knowledge_context: str = "") -> Any:
            captured["intake_knowledge_context"] = knowledge_context
            return await original_intake(project_obj, goal, knowledge_context=knowledge_context)

        runtime.planner.generate_plan = _capture_plan
        runtime.planner.generate_intake_questions = _capture_intake

        intake = client.post(
            f"/api/projects/{pid}/intake",
            json={"goal": "监控订单服务健康与证书"},
            headers=headers,
        )
        assert intake.status_code == 200
        assert "### [Knowledge: ops/servers/prod.md]" in captured["intake_knowledge_context"]
        assert "10.0.0.8" in captured["intake_knowledge_context"]

        planned = client.post(
            f"/api/projects/{pid}/plan",
            json={"answers": {"services": "order-api|https://example.com|/health", "interval_minutes": "10"}},
            headers=headers,
        )
        assert planned.status_code == 200
        assert "### [Knowledge: ops/servers/prod.md]" in captured["knowledge_context"]
        assert "10.0.0.8" in captured["knowledge_context"]

        # plan 更新接口也能更新 knowledge_mounts
        plan_payload = planned.json()["project"]["plan"]
        plan_update = client.put(
            f"/api/projects/{pid}/plan",
            json={"plan": plan_payload, "knowledge_mounts": ["ops"]},
            headers=headers,
        )
        assert plan_update.status_code == 200
        assert plan_update.json()["project"]["knowledge_mounts"] == ["ops"]

        # runtime 解析挂载知识（巡查执行时传给 analyzer 的上下文来源）
        refreshed = runtime.project_store.get(pid)
        assert refreshed is not None
        ctx = runtime.resolve_knowledge_context(refreshed.knowledge_mounts)
        assert "### [Knowledge: ops/servers/prod.md]" in ctx

        # --- 合同审查携带 knowledge_mounts ---
        contract_resp = client.post(
            "/api/contracts/reviews",
            json={
                "title": "保密协议",
                "filename": "nda.txt",
                "content_base64": base64.b64encode(
                    "保密协议\n第一条 保密期限\n保密期限为 10 年。".encode()
                ).decode("ascii"),
                "runtime": "builtin",
                "knowledge_mounts": ["contracts/templates"],
            },
            headers=headers,
        )
        assert contract_resp.status_code == 200, contract_resp.text
        review = contract_resp.json()["review"]
        assert review["knowledge_mounts"] == ["contracts/templates"]
        review_id = review["id"]

        detail: dict[str, Any] = {}
        for _ in range(120):
            resp = client.get(f"/api/contracts/reviews/{review_id}", headers=headers)
            assert resp.status_code == 200
            detail = resp.json()
            if detail["review"]["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert detail["review"]["status"] == "completed", detail["review"].get("error")
        assert any(event["event"] == "knowledge_mounted" for event in detail["audit"])
        assert detail["report"] is not None
