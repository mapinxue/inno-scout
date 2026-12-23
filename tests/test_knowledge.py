from __future__ import annotations

import base64
import io
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from inno_scout.config import AppSettings, PatrolConfig, PatrolDefaults, ServiceTarget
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


def make_rtf_doc_bytes() -> bytes:
    rtf = (
        "{\\rtf1\\ansi\\deff0 {\\fonttbl{\\f0 Arial;}}\n"
        "\\pard\\fs24 Restart order-api on 10.0.0.8\\par\n"
        "\\pard Backup config to /srv/backup\\par\n"
        "\\pard \\u20320?\\u22909?\\par\n"
        "}"
    )
    return rtf.encode("ascii")


def make_ole2_doc_bytes() -> bytes:
    header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504
    text = "Legacy Word 97 document text for 10.0.0.8"
    return header + b"\xff\xfe" + b"\x00" * 16 + text.encode("utf-16-le") + b"\x00" * 16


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


async def test_extractor_docx_markitdown_preserves_heading_and_table() -> None:
    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)

    _, markdown = await extractor.extract_to_markdown(
        "服务器手册.docx", raw_bytes=make_docx_bytes(), use_ai=False
    )
    _, body = split_frontmatter(markdown)
    # MarkItDown 保留标题层级与表格 Markdown 结构
    assert "# 运维手册" in body
    assert "| 服务 | 负责人 |" in body
    assert "| order-api | sre-team |" in body
    assert "| --- | --- |" in body
    assert "10.0.0.8" in body


async def test_extractor_html_markitdown_to_markdown() -> None:
    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)
    html = (
        b"<html><body>"
        b"<h1>Runbook</h1>"
        b"<p>Restart order-api on 10.0.0.8</p>"
        b"<ul><li>backup</li><li>deploy</li></ul>"
        b"</body></html>"
    )

    slug, markdown = await extractor.extract_to_markdown(
        "runbook.html", raw_bytes=html, use_ai=False
    )
    assert slug == "runbook.md"
    meta, body = split_frontmatter(markdown)
    assert meta["source_filename"] == "runbook.html"
    assert "# Runbook" in body
    assert "10.0.0.8" in body
    assert "backup" in body and "deploy" in body
    assert "<h1>" not in body and "<p>" not in body


async def test_extractor_doc_rtf_content() -> None:
    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)

    slug, markdown = await extractor.extract_to_markdown(
        "旧版运维手册.doc", raw_bytes=make_rtf_doc_bytes(), use_ai=False
    )
    assert slug == "旧版运维手册.md"
    meta, body = split_frontmatter(markdown)
    assert meta["source_filename"] == "旧版运维手册.doc"
    assert "Restart order-api on 10.0.0.8" in body
    assert "Backup config to /srv/backup" in body
    assert "你好" in body
    # 字体表等 RTF 控制组不应泄漏到正文
    assert "fonttbl" not in body
    assert "Arial" not in body


async def test_extractor_doc_misnamed_docx_bytes() -> None:
    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)

    slug, markdown = await extractor.extract_to_markdown(
        "伪装成doc的docx.doc", raw_bytes=make_docx_bytes(), use_ai=False
    )
    assert slug == "伪装成doc的docx.md"
    _, body = split_frontmatter(markdown)
    assert "10.0.0.8" in body
    assert "order-api" in body
    assert "sre-team" in body


async def test_extractor_doc_ole2_pure_python_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    from inno_scout.knowledge import extractor as extractor_module

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)

    slug, markdown = await extractor.extract_to_markdown(
        "历史合同.doc", raw_bytes=make_ole2_doc_bytes(), use_ai=False
    )
    assert slug == "历史合同.md"
    _, body = split_frontmatter(markdown)
    assert "Legacy Word 97 document text for 10.0.0.8" in body

    # 完全不可读的字节应抛出清晰的 ValueError
    with pytest.raises(ValueError):
        extractor_module.KnowledgeExtractor._extract_doc_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 128)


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


async def test_extractor_ai_distill_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from inno_scout.ai import ModelConfig
    from inno_scout.knowledge import extractor as extractor_module

    monkeypatch.setattr(
        extractor_module,
        "resolve_distill_candidates",
        lambda settings, model_config=None: ["builtin"],
    )
    settings = AppSettings(llm_api_key="sk-test", mock_ai=False)
    extractor = KnowledgeExtractor(
        settings,
        mock_ai=False,
        model_config=ModelConfig(openai_api_key="sk-test"),
    )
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
# Distillation engine cascade: codex -> claude_code -> builtin -> deterministic
# ---------------------------------------------------------------------------


def test_resolve_distill_candidates_priority_and_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from inno_scout.ai import ModelConfig
    from inno_scout.engines import ClaudeCodeEngine, CodexEngine
    from inno_scout.knowledge.extractor import resolve_distill_candidates

    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: "/usr/bin/codex")
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: "/usr/bin/claude")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    settings = AppSettings(llm_api_key="sk-test", state_db_path=Path("/tmp/unused-state.db"))
    all_configured = ModelConfig(
        openai_api_key="sk-test",
        openai_base_url="https://api.openai.com/v1",
        openai_model="gpt-test",
        anthropic_auth_token="tok-test",
        anthropic_base_url="https://api.anthropic.com",
        anthropic_model="claude-test",
    )
    assert resolve_distill_candidates(settings, all_configured) == [
        "codex",
        "claude_code",
        "builtin",
    ]

    # 未配置 Anthropic（关闭复用 OpenAI key）时跳过 claude_code
    no_anthropic = ModelConfig(
        openai_api_key="sk-test",
        reuse_openai_key_for_anthropic=False,
    )
    assert resolve_distill_candidates(settings, no_anthropic) == ["codex", "builtin"]

    # CLI 均不可用时只保留 builtin
    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: None)
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: None)
    assert resolve_distill_candidates(settings, all_configured) == ["builtin"]


async def test_generate_ai_analysis_cascade_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from inno_scout.ai import ModelConfig
    from inno_scout.engines import ClaudeCodeEngine, CodexEngine
    from inno_scout.knowledge import extractor as extractor_module
    from inno_scout.knowledge.extractor import generate_ai_analysis_with_engine

    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: "/usr/bin/codex")
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: "/usr/bin/claude")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    settings = AppSettings(
        llm_api_key="sk-test",
        mock_ai=False,
        state_db_path=Path("/tmp/unused-state.db"),
    )
    cfg = ModelConfig(
        openai_api_key="sk-test",
        anthropic_auth_token="tok-test",
        anthropic_base_url="https://api.anthropic.com",
    )
    source = "---\ntitle: 运维手册\n---\n\norder-api 部署在 10.0.0.8。"

    calls: list[str] = []

    async def _fake_cli(engine_kind: str, *args: Any, **kwargs: Any) -> str:
        calls.append(engine_kind)
        if engine_kind == "codex":
            raise RuntimeError("codex boom")
        return "## 核心要点摘要\n\n- claude 生成"

    monkeypatch.setattr(extractor_module, "_run_cli_distill", _fake_cli)

    output, engine = await generate_ai_analysis_with_engine(
        "ops.md", source, model_config=cfg, settings=settings
    )
    assert engine == "claude_code"
    assert calls == ["codex", "claude_code"]
    assert "claude 生成" in output

    # 两个 CLI 都失败 -> 级联到 builtin
    calls.clear()

    async def _fail_all_cli(engine_kind: str, *args: Any, **kwargs: Any) -> str:
        calls.append(engine_kind)
        raise RuntimeError(f"{engine_kind} boom")

    async def _fake_builtin(*args: Any, **kwargs: Any) -> str:
        calls.append("builtin")
        return "## 核心要点摘要\n\n- builtin 生成"

    monkeypatch.setattr(extractor_module, "_run_cli_distill", _fail_all_cli)
    monkeypatch.setattr(extractor_module, "_llm_ai_analysis", _fake_builtin)
    output, engine = await generate_ai_analysis_with_engine(
        "ops.md", source, model_config=cfg, settings=settings
    )
    assert engine == "builtin"
    assert calls == ["codex", "claude_code", "builtin"]
    assert "builtin 生成" in output

    # 全部失败 -> 确定性兜底
    async def _fail_builtin(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("builtin boom")

    monkeypatch.setattr(extractor_module, "_llm_ai_analysis", _fail_builtin)
    output, engine = await generate_ai_analysis_with_engine(
        "ops.md", source, model_config=cfg, settings=settings
    )
    assert engine == "deterministic"
    assert "## 核心要点摘要" in output

    # mock_ai 直接确定性兜底
    output, engine = await generate_ai_analysis_with_engine(
        "ops.md", source, mock_ai=True, model_config=cfg, settings=settings
    )
    assert engine == "deterministic"
    assert "## 核心要点摘要" in output


async def test_extractor_distill_cascade_uses_cli_when_codex_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from inno_scout.ai import ModelConfig
    from inno_scout.engines import ClaudeCodeEngine, CodexEngine
    from inno_scout.knowledge import extractor as extractor_module

    monkeypatch.setattr(CodexEngine, "resolve_binary", lambda self: "/usr/bin/codex")
    monkeypatch.setattr(ClaudeCodeEngine, "resolve_binary", lambda self: "/usr/bin/claude")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    seen: list[str] = []

    async def _fake_cli(engine_kind: str, system_prompt: str, user_prompt: str, **kwargs: Any) -> str:
        seen.append(engine_kind)
        if engine_kind == "codex":
            raise RuntimeError("codex boom")
        return "---\ntitle: CLI 提炼\ntags: [ops]\n---\n\n## 核心摘要\n\nclaude_code 生成。"

    monkeypatch.setattr(extractor_module, "_run_cli_distill", _fake_cli)
    settings = AppSettings(llm_api_key="sk-test", mock_ai=False)
    extractor = KnowledgeExtractor(
        settings,
        mock_ai=False,
        model_config=ModelConfig(
            openai_api_key="sk-test",
            anthropic_auth_token="tok-test",
            anthropic_base_url="https://api.anthropic.com",
        ),
    )
    slug, markdown = await extractor.extract_to_markdown(
        "servers.txt", raw_text="order-api 部署在 10.0.0.8"
    )
    assert slug == "servers.md"
    assert seen == ["codex", "claude_code"]
    meta, body = split_frontmatter(markdown)
    assert meta["title"] == "CLI 提炼"
    assert meta["ai_extracted"] is True
    assert "claude_code 生成" in body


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
    assert "知识库挂载参考清单" in summary.context_markdown
    assert "### [Knowledge:" not in summary.context_markdown
    assert "`docs/a.md`" in summary.context_markdown
    assert "`docs/sub/b.md`" in summary.context_markdown
    assert "`c.md`" in summary.context_markdown
    assert "`other/d.md`" not in summary.context_markdown
    assert "原文件提取全文" not in summary.context_markdown
    assert summary.total_chars == len(summary.context_markdown)
    assert [ref.path for ref in summary.references] == summary.files
    for ref in summary.references:
        assert 20 <= len(ref.description) <= 80
        assert ref.title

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
    limited = store.resolve_mounts(["docs", "c.md"], max_chars=500)
    assert limited.total_chars <= 500
    assert limited.total_chars == len(limited.context_markdown)
    assert limited.file_count >= 1


# ---------------------------------------------------------------------------
# ProjectStore migrations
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
# Web API: /api/knowledge/* + project knowledge mounts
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
        assert "# 运维手册" in docx_note["body"]
        assert "10.0.0.8" in docx_note["body"]
        # use_ai=False 不触发 AI 分析
        assert docx_note["ai_status"] == "idle"
        assert docx_note["ai_analysis"] == ""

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
        assert "`ops/docs/server-manual.md`" in summary["context_markdown"]
        assert "### [Knowledge:" not in summary["context_markdown"]
        assert len(summary["references"]) == 3
        for ref in summary["references"]:
            assert 20 <= len(ref["description"]) <= 80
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


def test_knowledge_api_extract_doc(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        resp = client.post(
            "/api/knowledge/extract",
            json={
                "filename": "旧版手册.doc",
                "content_base64": base64.b64encode(make_rtf_doc_bytes()).decode("ascii"),
                "folder": "ops/docs",
                "hint": "运维",
                "use_ai": False,
                "target_name": "legacy-manual",
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        note = resp.json()["note"]
        assert note["path"] == "ops/docs/legacy-manual.md"
        assert note["source_filename"] == "旧版手册.doc"
        assert note["ai_extracted"] is False
        assert "Restart order-api on 10.0.0.8" in note["body"]
        assert "Backup config to /srv/backup" in note["body"]

        fetched = client.get("/api/knowledge/notes", params={"path": "ops/docs/legacy-manual.md"}, headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["note"]["source_filename"] == "旧版手册.doc"


def test_project_api_with_knowledge_mounts(tmp_path: Path) -> None:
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
        captured: dict[str, Any] = {}
        original_plan = runtime.planner.generate_plan

        async def _capture_plan(
            project_obj: Any,
            answers: dict[str, Any],
            *,
            knowledge_context: str = "",
            knowledge_store: Any = None,
            knowledge_mounts: list[str] | None = None,
        ) -> Any:
            captured["knowledge_context"] = knowledge_context
            captured["knowledge_store"] = knowledge_store
            captured["knowledge_mounts"] = knowledge_mounts
            return await original_plan(
                project_obj,
                answers,
                knowledge_context=knowledge_context,
                knowledge_store=knowledge_store,
                knowledge_mounts=knowledge_mounts,
            )

        original_intake = runtime.planner.generate_intake_questions

        async def _capture_intake(
            project_obj: Any,
            goal: str,
            *,
            knowledge_context: str = "",
            knowledge_store: Any = None,
            knowledge_mounts: list[str] | None = None,
        ) -> Any:
            captured["intake_knowledge_context"] = knowledge_context
            captured["intake_mounts"] = knowledge_mounts
            return await original_intake(
                project_obj,
                goal,
                knowledge_context=knowledge_context,
                knowledge_store=knowledge_store,
                knowledge_mounts=knowledge_mounts,
            )

        runtime.planner.generate_plan = _capture_plan
        runtime.planner.generate_intake_questions = _capture_intake

        intake = client.post(
            f"/api/projects/{pid}/intake",
            json={"goal": "监控订单服务健康与证书"},
            headers=headers,
        )
        assert intake.status_code == 200
        assert "`ops/servers/prod.md`" in captured["intake_knowledge_context"]
        assert "### [Knowledge:" not in captured["intake_knowledge_context"]
        assert captured["intake_mounts"] == ["ops/servers/prod.md", "ops"]

        planned = client.post(
            f"/api/projects/{pid}/plan",
            json={"answers": {"services": "order-api|https://example.com|/health", "interval_minutes": "10"}},
            headers=headers,
        )
        assert planned.status_code == 200
        assert "`ops/servers/prod.md`" in captured["knowledge_context"]
        assert "### [Knowledge:" not in captured["knowledge_context"]
        assert captured["knowledge_mounts"] == ["ops/servers/prod.md", "ops"]
        assert captured["knowledge_store"] is runtime.knowledge_store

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
        assert "`ops/servers/prod.md`" in ctx
        assert "### [Knowledge:" not in ctx


# ---------------------------------------------------------------------------
# Knowledge Management v2: strict format validation, AI sidecar, move, mounts
# ---------------------------------------------------------------------------


def _wait_for_ai(client: Any, headers: dict[str, str], path: str, timeout: float = 5.0) -> Any:
    deadline = time.time() + timeout
    last: Any = None
    while time.time() < deadline:
        resp = client.get("/api/knowledge/notes", params={"path": path}, headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()["note"]
        if last["ai_status"] in {"ready", "failed"}:
            return last
        time.sleep(0.02)
    raise AssertionError(f"AI 分析未在超时时间内完成: {last}")


def test_knowledge_extract_rejects_unsupported_formats(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        for filename in ["photo.png", "video.mp4", "archive.zip"]:
            resp = client.post(
                "/api/knowledge/extract",
                json={
                    "filename": filename,
                    "content_base64": base64.b64encode(b"not-a-document").decode("ascii"),
                    "folder": "ops",
                },
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
            assert "不支持该文件格式" in resp.json()["detail"]
        assert client.get("/api/knowledge/tree", headers=headers).json()["total_files"] == 0

    extractor = KnowledgeExtractor(AppSettings(mock_ai=True), mock_ai=True)
    with pytest.raises(ValueError, match="不支持该文件格式"):
        extractor.extract_text("photo.png", raw_bytes=b"xxxx")


def test_knowledge_extract_fast_original_md_and_background_ai(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        resp = client.post(
            "/api/knowledge/extract",
            json={
                "filename": "服务器手册.docx",
                "content_base64": base64.b64encode(make_docx_bytes()).decode("ascii"),
                "folder": "ops/docs",
                "hint": "运维",
                "target_name": "server-manual",
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        note = resp.json()["note"]
        # 原始 Markdown 全文立刻可用（未经过 AI 改写）
        assert note["path"] == "ops/docs/server-manual.md"
        assert note["source_filename"] == "服务器手册.docx"
        assert "# 运维手册" in note["body"]
        assert "| order-api | sre-team |" in note["body"]
        assert note["ai_status"] in {"running", "pending", "ready"}

        ready = _wait_for_ai(client, headers, "ops/docs/server-manual.md")
        assert ready["ai_status"] == "ready"
        assert ready["ai_path"] == ".ai/ops/docs/server-manual.md"
        assert "## 核心要点摘要" in ready["ai_analysis"]
        assert "## 关键实体与参数" in ready["ai_analysis"]
        assert "## 规则、风险与约束" in ready["ai_analysis"]
        assert "## AI 调用与检索指引" in ready["ai_analysis"]
        assert "10.0.0.8" in ready["body"]

        # 关联 sidecar 文件真实存在于 .ai/ 下
        sidecar = app.state.runtime.knowledge_store.root_dir / ".ai/ops/docs/server-manual.md"
        assert sidecar.is_file()
        assert "source_note: ops/docs/server-manual.md" in sidecar.read_text(encoding="utf-8")

        tree = client.get("/api/knowledge/tree", headers=headers).json()
        assert tree["total_files"] == 1

        def _find_file(nodes: list[dict[str, Any]]) -> dict[str, Any] | None:
            for node in nodes:
                if node["kind"] == "file":
                    return node
                found = _find_file(node["children"])
                if found:
                    return found
            return None

        file_node = _find_file(tree["tree"])
        assert file_node is not None
        assert file_node["ai_status"] == "ready"
        assert file_node["has_ai_analysis"] is True


def test_knowledge_ai_analysis_edit_move_and_mounts(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    runtime = app.state.runtime
    with TestClient(app) as client:
        headers = _login(client)
        client.post(
            "/api/knowledge/extract",
            json={
                "filename": "runbook.txt",
                "raw_text": "生产服务器 10.0.0.8 运行 order-api。\n红线：禁止直接修改生产数据库。",
                "folder": "ops",
                "use_ai": False,
                "target_name": "runbook",
            },
            headers=headers,
        )
        path = "ops/runbook.md"

        # PUT /api/knowledge/ai-analysis 编辑分析内容并持久化
        edited = client.put(
            "/api/knowledge/ai-analysis",
            json={"path": path, "content": "## 核心要点摘要\n\n- 人工修订后的 AI 分析"},
            headers=headers,
        )
        assert edited.status_code == 200, edited.text
        note = edited.json()["note"]
        assert note["ai_status"] == "ready"
        assert note["ai_analysis"] == "## 核心要点摘要\n\n- 人工修订后的 AI 分析"
        assert note["ai_path"] == ".ai/ops/runbook.md"
        assert note["ai_updated_at"]

        fetched = client.get("/api/knowledge/notes", params={"path": path}, headers=headers).json()
        assert fetched["note"]["ai_analysis"] == note["ai_analysis"]

        # POST /api/knowledge/ai-analysis/trigger 触发后台重新分析
        triggered = client.post(
            "/api/knowledge/ai-analysis/trigger",
            json={"path": path, "hint": "重点看红线"},
            headers=headers,
        )
        assert triggered.status_code == 200, triggered.text
        assert triggered.json()["note"]["ai_status"] in {"running", "pending", "ready"}
        ready = _wait_for_ai(client, headers, path)
        assert ready["ai_status"] == "ready"
        assert "## AI 调用与检索指引" in ready["ai_analysis"]

        # resolve_mounts 输出轻量 Reference Manifest（路径 / 标题 / 描述 / AI 分析链接），不展开原文
        summary = runtime.knowledge_store.resolve_mounts([path])
        assert summary.file_count == 1
        ctx = summary.context_markdown
        assert "`ops/runbook.md`" in ctx
        assert "### [Knowledge: ops/runbook.md]" not in ctx
        assert "原文件提取全文" not in ctx
        assert len(summary.references) == 1
        ref = summary.references[0]
        assert ref.has_ai_analysis is True
        assert ref.ai_path == ".ai/ops/runbook.md"
        assert 20 <= len(ref.description) <= 80
        assert ready["ai_analysis"].strip() not in ctx

        # POST /api/knowledge/notes/move 同时移动 .md 与 .ai sidecar
        moved = client.post(
            "/api/knowledge/notes/move",
            json={"old_path": path, "target_folder": "ops/archive", "new_name": "runbook-v2"},
            headers=headers,
        )
        assert moved.status_code == 200, moved.text
        moved_note = moved.json()["note"]
        assert moved_note["path"] == "ops/archive/runbook-v2.md"
        assert moved_note["ai_status"] == "ready"
        assert moved_note["ai_path"] == ".ai/ops/archive/runbook-v2.md"
        assert moved_note["ai_analysis"] == ready["ai_analysis"].strip()

        root = runtime.knowledge_store.root_dir
        assert (root / "ops/archive/runbook-v2.md").is_file()
        assert not (root / "ops/runbook.md").exists()
        assert (root / ".ai/ops/archive/runbook-v2.md").is_file()
        assert not (root / ".ai/ops/runbook.md").exists()
        sidecar_text = (root / ".ai/ops/archive/runbook-v2.md").read_text(encoding="utf-8")
        assert "source_note: ops/archive/runbook-v2.md" in sidecar_text

        # 删除笔记时清理 sidecar
        deleted = client.delete(
            "/api/knowledge/notes", params={"path": "ops/archive/runbook-v2.md"}, headers=headers
        )
        assert deleted.status_code == 200
        assert not (root / ".ai/ops/archive/runbook-v2.md").exists()


def test_store_sidecar_kept_in_sync_on_rename_and_delete_folder(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.save_note("ops/prod.md", "# prod\n\n10.0.0.8")
    store.save_ai_analysis("ops/prod.md", "## 核心要点摘要\n\n- prod 分析")
    assert store.get_note("ops/prod.md").ai_path == ".ai/ops/prod.md"

    # save_note 重命名同步移动 sidecar
    store.save_note("ops/prod.md", "# prod v2\n", new_path="ops/prod-v2.md")
    assert not (store.root_dir / ".ai/ops/prod.md").exists()
    moved_note = store.get_note("ops/prod-v2.md")
    assert moved_note.ai_status == "ready"
    assert "prod 分析" in moved_note.ai_analysis
    assert moved_note.ai_path == ".ai/ops/prod-v2.md"

    # set_ai_status 保留已有分析正文
    store.set_ai_status("ops/prod-v2.md", "running")
    running = store.get_note("ops/prod-v2.md")
    assert running.ai_status == "running"
    assert "prod 分析" in running.ai_analysis

    # rename_folder 同步移动 .ai 子树
    store.rename_folder("ops", "infra")
    assert (store.root_dir / ".ai/infra/prod-v2.md").is_file()
    assert not (store.root_dir / ".ai/ops").exists()
    renamed_note = store.get_note("infra/prod-v2.md")
    assert renamed_note.ai_path == ".ai/infra/prod-v2.md"
    assert "prod 分析" in renamed_note.ai_analysis

    # delete_folder(recursive) 清理 sidecar
    store.delete_folder("infra", recursive=True)
    assert not (store.root_dir / ".ai/infra").exists()
    assert store.get_ai_analysis("infra/prod-v2.md")["ai_status"] == "idle"


def test_store_ai_engine_persisted_in_sidecar_frontmatter(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.save_note("ops/prod.md", "# prod\n\n10.0.0.8")

    note = store.save_ai_analysis("ops/prod.md", "## 核心要点摘要\n\n- prod 分析", ai_engine="codex")
    assert note.ai_engine == "codex"
    sidecar = store.root_dir / ".ai/ops/prod.md"
    meta, _body = split_frontmatter(sidecar.read_text(encoding="utf-8"))
    assert meta["ai_engine"] == "codex"
    assert meta["ai_status"] == "ready"
    assert store.get_note("ops/prod.md").ai_engine == "codex"

    # 状态更新保留已有 ai_engine
    store.set_ai_status("ops/prod.md", "running")
    assert store.get_note("ops/prod.md").ai_engine == "codex"

    # 未显式传入 ai_engine 时保留已有值
    store.save_ai_analysis("ops/prod.md", "## 核心要点摘要\n\n- 新分析")
    assert store.get_note("ops/prod.md").ai_engine == "codex"


def test_knowledge_api_exposes_ai_engine(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        resp = client.post(
            "/api/knowledge/extract",
            json={
                "filename": "runbook.txt",
                "raw_text": "生产服务器 10.0.0.8 运行 order-api。\n红线：禁止直接修改生产数据库。",
                "folder": "ops",
                "target_name": "runbook",
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        ready = _wait_for_ai(client, headers, "ops/runbook.md")
        assert ready["ai_status"] == "ready"
        assert ready["ai_engine"] == "deterministic"

        fetched = client.get(
            "/api/knowledge/notes", params={"path": "ops/runbook.md"}, headers=headers
        )
        assert fetched.status_code == 200
        assert fetched.json()["note"]["ai_engine"] == "deterministic"

        sidecar = (
            app.state.runtime.knowledge_store.root_dir / ".ai/ops/runbook.md"
        ).read_text(encoding="utf-8")
        meta, _body = split_frontmatter(sidecar)
        assert meta["ai_engine"] == "deterministic"



# ---------------------------------------------------------------------------
# Lightweight Reference Manifest + On-Demand Reading Tools
# ---------------------------------------------------------------------------


def test_short_description_parsing_and_fallback() -> None:
    from inno_scout.knowledge.extractor import extract_short_description

    analysis = (
        "## 文件描述\n\n"
        "本文档记录订单服务生产服务器清单与重启流程，Agent 排查 10.0.0.8 故障时应优先读取。\n\n"
        "## 核心要点摘要\n\n- order-api 在 10.0.0.8\n"
    )
    desc = extract_short_description(analysis)
    assert 20 <= len(desc) <= 80
    assert "订单服务生产服务器清单" in desc
    assert "核心要点摘要" not in desc

    # 缺失章节 -> 从原文 + 标题确定性派生，且不超过 80 字
    long_text = "生产服务器 10.0.0.8 运行 order-api 服务，重启前必须确认没有进行中的订单任务。" * 3
    fallback = extract_short_description(
        "## 核心要点摘要\n\n- 无描述", fallback_text=long_text, title="生产服务器清单"
    )
    assert 20 <= len(fallback) <= 80
    assert fallback.startswith("生产服务器清单")
    assert fallback.endswith("…")

    # 过短章节会被补足到 20 字以上
    short = extract_short_description("## 文件描述\n\n运维手册\n\n## 核心要点摘要\n")
    assert 20 <= len(short) <= 80

    # 英文超长描述在词边界截断（不截断半个单词）
    english_source = (
        "This document describes the production order service runbook and restart procedures in detail."
    )
    english = extract_short_description(
        f"## 文件描述\n\n{english_source}\n\n## 核心要点摘要\n"
    )
    assert 20 <= len(english) <= 80
    assert english.endswith("…")
    assert english[:-1].split(" ")[-1] in english_source.split()

    # 确定性 AI 分析包含 ## 文件描述
    from inno_scout.knowledge.extractor import deterministic_ai_analysis

    det = deterministic_ai_analysis(
        "生产服务器 10.0.0.8 运行 order-api。\n红线：禁止直接修改生产数据库。",
        filename="runbook.txt",
        title="运维手册",
    )
    assert det.startswith("## 文件描述")
    assert det.index("## 文件描述") < det.index("## 核心要点摘要")
    assert 20 <= len(extract_short_description(det)) <= 80


def test_resolve_mounts_manifest_is_lightweight(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    long_body = "## 原始正文\n\n" + "这是不应被整段注入到上下文中的长正文内容。" * 40
    store.save_note(
        "ops/prod.md",
        "---\n"
        "title: 生产服务器\n"
        "summary: 订单服务生产主机清单与部署信息，排查服务异常时优先读取。\n"
        "---\n\n"
        f"{long_body}",
    )
    store.save_ai_analysis(
        "ops/prod.md",
        "## 文件描述\n\n订单服务生产主机清单与部署信息说明，Agent 排查服务异常时优先读取。\n\n"
        "## 核心要点摘要\n\n- " + "AI 提炼内容" * 50,
    )

    summary = store.resolve_mounts(["ops"])
    ctx = summary.context_markdown
    assert summary.file_count == 1
    assert summary.files == ["ops/prod.md"]
    assert "`ops/prod.md`" in ctx
    assert "原文件提取全文" not in ctx
    assert "AI 提炼内容" not in ctx
    assert "这是不应被整段注入到上下文中的长正文内容" not in ctx
    assert len(ctx) < 1000
    ref = summary.references[0]
    assert ref.path == "ops/prod.md"
    assert ref.title == "生产服务器"
    assert 20 <= len(ref.description) <= 80
    assert ref.has_ai_analysis is True
    assert ref.ai_path == ".ai/ops/prod.md"
    assert ref.size_bytes > 0


def test_save_ai_analysis_syncs_short_description_to_summary(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    body = "# 生产服务器清单\n\n" + "订单服务部署在 10.0.0.8，重启前先确认无进行中订单。" * 10
    store.save_note(
        "ops/prod.md",
        f"---\ntitle: 生产服务器清单\ntags: [ops]\n---\n\n{body}",
    )

    analysis = (
        "## 文件描述\n\n"
        "记录订单服务生产主机清单与重启流程，Agent 排查 10.0.0.8 故障时应先读取本文档。\n\n"
        "## 核心要点摘要\n\n- order-api 运行在 10.0.0.8\n"
    )
    note = store.save_ai_analysis("ops/prod.md", analysis, ai_engine="codex")
    assert 20 <= len(note.summary) <= 80
    assert "订单服务生产主机清单与重启流程" in note.summary
    assert note.body.strip() == body.strip()  # 主笔记正文保持不变
    assert "order-api 运行在 10.0.0.8" in note.ai_analysis

    meta, persisted_body = split_frontmatter(
        (store.root_dir / "ops/prod.md").read_text(encoding="utf-8")
    )
    assert meta["summary"] == note.summary
    assert meta["tags"] == ["ops"]
    assert persisted_body.strip() == body.strip()

    # 分析缺少 ## 文件描述 时，从主笔记正文确定性派生并同步
    store.save_ai_analysis("ops/prod.md", "## 核心要点摘要\n\n- 无描述章节")
    fallback_note = store.get_note("ops/prod.md")
    assert 20 <= len(fallback_note.summary) <= 80
    assert "生产服务器清单" in fallback_note.summary


def test_read_mounted_file_parts_and_scope_isolation(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.save_note(
        "ops/prod.md",
        "---\ntitle: 生产服务器\n---\n\n## 原文\n\norder-api 运行在 10.0.0.8。",
    )
    store.save_note(
        "secret/other.md",
        "---\ntitle: 未挂载\n---\n\n机密内容 secret-token",
    )
    store.save_ai_analysis(
        "ops/prod.md",
        "## 文件描述\n\n记录订单服务生产主机信息，Agent 排查 10.0.0.8 故障时应优先读取。\n\n"
        "## 核心要点摘要\n\n- AI 提炼：order-api 在 10.0.0.8",
    )

    analysis = store.read_mounted_file(["ops"], "ops/prod.md", part="analysis")
    assert "AI 提炼：order-api" in analysis["content"]
    assert analysis["has_ai_analysis"] is True
    assert analysis["ai_path"] == ".ai/ops/prod.md"
    assert analysis["description"] == store.get_note("ops/prod.md").summary
    assert 20 <= len(analysis["description"]) <= 80

    original = store.read_mounted_file(["ops"], "ops/prod.md", part="original")
    assert "order-api 运行在 10.0.0.8" in original["content"]
    assert "AI 提炼" not in original["content"]

    both = store.read_mounted_file(["ops"], "ops/prod.md", part="both")
    assert "## AI 分析" in both["content"]
    assert "## 原文件提取全文" in both["content"]
    assert "AI 提炼：order-api" in both["content"]
    assert "order-api 运行在 10.0.0.8" in both["content"]

    # 严格作用域隔离：未挂载 / 越界文件一律拒绝
    with pytest.raises(ValueError, match="未挂载"):
        store.read_mounted_file(["ops"], "secret/other.md")
    with pytest.raises(ValueError):
        store.read_mounted_file(["ops"], "../secret.md")
    with pytest.raises(ValueError):
        store.read_mounted_file(["ops"], "ops/prod.md", part="invalid")
    with pytest.raises(ValueError, match="未挂载"):
        store.read_mounted_file(["missing"], "ops/prod.md")

    # max_chars 截断
    short = store.read_mounted_file(["ops"], "ops/prod.md", part="both", max_chars=30)
    assert short["truncated"] is True
    assert len(short["content"]) == 30


def test_search_mounted_files(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.save_note(
        "ops/prod.md",
        "---\ntitle: 生产服务器\n"
        "summary: 订单服务生产主机清单与端口配置，排查服务异常时阅读。\n---\n\n"
        "order-api 部署在 10.0.0.8，端口 8080。",
    )
    store.save_note(
        "ops/runbook.md",
        "---\ntitle: 运维手册\n"
        "summary: 记录常见故障处理步骤与回滚命令，值班人员参考使用。\n---\n\n"
        "重启命令：systemctl restart order-api。",
    )
    store.save_note(
        "other/secret.md",
        "---\ntitle: 其他\n"
        "summary: 未挂载的机密文档，不应出现在检索结果中。\n---\n\n"
        "order-api 机密密钥 secret-key",
    )
    store.save_ai_analysis(
        "ops/prod.md",
        "## 文件描述\n\n订单服务生产主机清单与端口配置说明，Agent 排查 10.0.0.8 故障时读取。\n\n"
        "## 核心要点摘要\n\n- 关键端口：8080\n- 主机关联：ORDER-API",
    )

    results = store.search_mounted_files(["ops"], "order-api")
    paths = [r["path"] for r in results]
    assert "ops/prod.md" in paths and "ops/runbook.md" in paths
    assert "other/secret.md" not in paths
    for item in results:
        assert item["snippet"]
        assert 20 <= len(item["description"]) <= 80
        assert item["matched_in"] in {"analysis", "original", "both"}

    # 仅命中 .ai 分析的独有关键词
    ai_only = store.search_mounted_files(["ops"], "关键端口")
    assert ai_only and ai_only[0]["path"] == "ops/prod.md"
    assert ai_only[0]["matched_in"] == "analysis"
    assert "8080" in ai_only[0]["snippet"]

    # 大小写不敏感 + limit + 空查询
    limited = store.search_mounted_files(["ops"], "ORDER-API", limit=1)
    assert len(limited) == 1
    assert store.search_mounted_files(["ops"], "   ") == []
    assert store.search_mounted_files([], "order-api") == []


def test_materialize_mounted_workspace(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "vault")
    store.save_note(
        "ops/prod.md",
        "---\ntitle: 生产服务器\n---\n\norder-api 部署在 10.0.0.8",
    )
    store.save_note(
        "ops/runbook.md",
        "---\ntitle: 运维手册\n---\n\n重启命令：systemctl restart order-api",
    )
    store.save_note("other/not-mounted.md", "未挂载内容")
    store.save_ai_analysis(
        "ops/prod.md",
        "## 文件描述\n\n记录订单服务生产主机与部署地址，Agent 排查 10.0.0.8 故障时读取。\n\n"
        "## 核心要点摘要\n\n- order-api 在 10.0.0.8",
    )

    dest = tmp_path / "workspace" / "knowledge"
    out = store.materialize_mounted_workspace(["ops"], dest)
    assert out == dest

    index = (dest / "INDEX.md").read_text(encoding="utf-8")
    assert "ops/prod.md" in index and "ops/runbook.md" in index
    assert "other/not-mounted.md" not in index
    assert "files/<path>" in index and "ai/<path>" in index

    prod_file = dest / "files/ops/prod.md"
    assert prod_file.is_file()
    assert "order-api 部署在 10.0.0.8" in prod_file.read_text(encoding="utf-8")
    assert (dest / "files/ops/runbook.md").is_file()

    prod_ai = dest / "ai/ops/prod.md"
    assert prod_ai.is_file()
    assert "order-api 在 10.0.0.8" in prod_ai.read_text(encoding="utf-8")
    assert not (dest / "ai/ops/runbook.md").exists()
    assert not (dest / "files/other/not-mounted.md").exists()


def test_openai_analyzer_and_planner_register_knowledge_tools(tmp_path: Path) -> None:
    from inno_scout.analyzer.llm import OpenAIAnalyzer
    from inno_scout.projects.planner import ProjectPlanner

    expected = {
        "list_mounted_knowledge",
        "search_mounted_knowledge",
        "read_knowledge_file",
    }
    analyzer = OpenAIAnalyzer(
        api_key="sk-test",
        base_url="http://localhost:9/v1",
        model="test-model",
    )
    assert expected <= set(analyzer._agent._function_toolset.tools)

    planner = ProjectPlanner(
        AppSettings(llm_api_key="sk-test", state_db_path=tmp_path / "state.db"),
        knowledge_store=KnowledgeStore(tmp_path / "vault"),
    )
    intake_agent, plan_agent = planner._get_agents()
    assert intake_agent is not None and plan_agent is not None
    for agent in (intake_agent, plan_agent):
        assert expected <= set(agent._function_toolset.tools)
