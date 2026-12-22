from __future__ import annotations

import io
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inno_scout.ai import build_chat_model
from inno_scout.config import AppSettings
from inno_scout.knowledge.store import (
    normalize_metadata,
    render_frontmatter,
    split_frontmatter,
)

PLAIN_TEXT_SUFFIXES = {
    ".md",
    ".markdown",
    ".txt",
    ".yaml",
    ".yml",
    ".json",
    ".csv",
    ".log",
    ".ini",
    ".conf",
}

KNOWLEDGE_SYSTEM_PROMPT = """你是一名企业知识库整理专家，负责把原始材料蒸馏为结构清晰、可直接被 AI Agent 消费的 Markdown 知识文档。

输出要求（严格遵守）：
1. 只输出一份完整的 Markdown 文档，不要输出任何额外解释或代码围栏；
2. 文档开头必须包含 YAML frontmatter，字段包括：
   - title：简洁准确的中文标题
   - summary：2-3 句核心摘要
   - tags：3-6 个关键词标签（YAML 列表）
   - source_filename：来源文件名
   - ai_extracted: true
   - updated_at：ISO 时间
3. 正文必须使用清晰的分级标题（##）组织，建议包含以下结构化章节：
   - ## 核心摘要
   - ## 关键实体、配置与术语
   - ## 规则、红线与约束
   - ## AI 执行指引（面向 AI Agent 的可操作说明）
4. 忠实保留原文中的事实、数值、配置项、专有名词与约束条款，不臆造、不遗漏关键信息；
5. 表格、清单与代码片段用标准 Markdown 表达，便于检索与引用。"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _slugify_filename(filename: str, hint: str = "") -> str:
    stem = Path(filename or "").stem if filename else ""
    if not stem and hint:
        stem = hint
    stem = re.sub(r"[^\w\u4e00-\u9fff.-]+", "-", stem, flags=re.UNICODE)
    stem = re.sub(r"-{2,}", "-", stem).strip("-._ ")
    stem = stem[:60].strip(".-_ ")
    if not stem or stem.startswith("."):
        stem = "knowledge-note"
    return f"{stem}.md"


def _default_title(filename: str, hint: str = "") -> str:
    stem = Path(filename or "").stem.strip() if filename else ""
    if stem:
        return stem
    if hint.strip():
        return hint.strip()[:60]
    return "未命名知识文档"


def _strip_code_fence(text: str) -> str:
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped


def _derive_key_points(text: str, limit: int = 8) -> list[str]:
    points: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line in {"---"}:
            continue
        candidate = ""
        if re.match(r"^#{1,6}\s+", line):
            candidate = re.sub(r"^#{1,6}\s+", "", line).strip()
        elif re.match(r"^[-*+•]\s+", line):
            candidate = re.sub(r"^[-*+•]\s+", "", line).strip()
        elif re.match(r"^\d+[.、)）]\s+", line):
            candidate = re.sub(r"^\d+[.、)）]\s+", "", line).strip()
        elif "：" in line or ":" in line:
            candidate = line
        if candidate and 4 <= len(candidate) <= 160 and candidate not in seen:
            seen.add(candidate)
            points.append(candidate)
        if len(points) >= limit:
            break
    if not points:
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if line and line != "---" and not line.startswith("|"):
                points.append(line[:160])
            if len(points) >= 3:
                break
    return points


def _derive_summary(text: str, max_chars: int = 160) -> str:
    compact = re.sub(r"\s+", " ", text or "").strip()
    if not compact:
        return ""
    if len(compact) <= max_chars:
        return compact
    return compact[:max_chars].rstrip() + "…"


def _derive_tags(hint: str) -> list[str]:
    if not (hint or "").strip():
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for token in re.split(r"[,，;；、\s]+", hint.strip()):
        clean = token.strip()
        if clean and clean not in seen:
            seen.add(clean)
            tags.append(clean)
        if len(tags) >= 6:
            break
    return tags


def deterministic_markdown(
    text: str,
    *,
    filename: str = "",
    hint: str = "",
    ai_extracted: bool = False,
) -> str:
    """确定性兜底：把原始文本整理成带 YAML frontmatter 的结构化 Markdown。"""
    title = _default_title(filename, hint)
    summary = _derive_summary(text)
    points = _derive_key_points(text)
    meta: dict[str, Any] = {
        "title": title,
        "summary": summary,
        "tags": _derive_tags(hint),
        "source_filename": filename,
        "ai_extracted": ai_extracted,
        "updated_at": _now_iso(),
    }
    body_lines = [f"# {title}", "", "## 摘要", "", summary or "（暂无摘要）", "", "## 关键要点", ""]
    if points:
        body_lines.extend(f"- {point}" for point in points)
    else:
        body_lines.append("- （原文较短，无额外要点）")
    body_lines.extend(["", "## 结构化正文", "", (text or "").strip()])
    return render_frontmatter(meta, "\n".join(body_lines))


class KnowledgeExtractor:
    """把上传的原始材料（Word / PDF / 纯文本）提取并蒸馏为 AI-Ready Markdown。"""

    def __init__(
        self,
        settings: AppSettings,
        *,
        mock_ai: bool = False,
        settings_provider: Callable[[], AppSettings] | None = None,
    ) -> None:
        self.settings = settings
        self.mock_ai = mock_ai
        self._settings_provider = settings_provider
        self._agent: Any = None
        self._agent_key: tuple[str, str, str, float] | None = None

    def _effective_settings(self) -> AppSettings:
        if self._settings_provider is not None:
            try:
                return self._settings_provider()
            except Exception:  # noqa: BLE001 - 动态解析失败时回退到初始配置
                return self.settings
        return self.settings

    def _is_mock(self, settings: AppSettings | None = None) -> bool:
        current = settings or self._effective_settings()
        return (
            self.mock_ai
            or bool(getattr(current, "mock_ai", False))
            or not bool(current.llm_api_key.strip())
        )

    # --- raw text extraction ---

    def extract_text(
        self,
        filename: str,
        raw_bytes: bytes | None = None,
        raw_text: str | None = None,
    ) -> str:
        if raw_text is not None and raw_text != "":
            return raw_text
        if raw_bytes is None:
            raise ValueError("raw_bytes 与 raw_text 不能同时为空")
        suffix = Path(filename or "").suffix.lower()
        if suffix == ".docx":
            return self._extract_docx(raw_bytes)
        if suffix == ".pdf":
            return self._extract_pdf(raw_bytes)
        return raw_bytes.decode("utf-8", errors="replace")

    @staticmethod
    def _extract_docx(raw_bytes: bytes) -> str:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = Document(io.BytesIO(raw_bytes))
        parts: list[str] = []
        for child in doc.element.body.iterchildren():
            tag = child.tag
            if tag.endswith("}p"):
                text = (Paragraph(child, doc).text or "").strip()
                if text:
                    parts.append(text)
            elif tag.endswith("}tbl"):
                table = Table(child, doc)
                for row in table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(cells):
                        parts.append("| " + " | ".join(cells) + " |")
        return "\n\n".join(parts)

    @staticmethod
    def _extract_pdf(raw_bytes: bytes) -> str:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages: list[str] = []
        for page in reader.pages:
            try:
                text = (page.extract_text() or "").strip()
            except Exception:  # noqa: BLE001
                text = ""
            if text:
                pages.append(text)
        return "\n\n".join(pages)

    # --- AI distillation ---

    def _get_agent(self) -> Any:
        settings = self._effective_settings()
        signature = (
            settings.llm_api_key.strip(),
            settings.llm_base_url.strip(),
            settings.llm_model.strip(),
            float(settings.llm_timeout_seconds),
        )
        if self._agent is not None and (
            self._agent_key is None or self._agent_key == signature
        ):
            # 外部注入（测试）或配置未变化时复用已有 Agent
            return self._agent

        from pydantic_ai import Agent

        chat_model = build_chat_model(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
        self._agent = Agent(
            model=chat_model,
            output_type=str,
            instructions=KNOWLEDGE_SYSTEM_PROMPT,
            retries=1,
            model_settings={"temperature": 0.2},
        )
        self._agent_key = signature
        return self._agent

    async def _ai_distill(
        self,
        source_text: str,
        *,
        filename: str,
        hint: str,
        title: str,
        existing: bool = False,
    ) -> str:
        prompt_lines = [
            f"来源文件名：{filename or '(未知)'}",
            f"建议标题：{title}",
            f"用户提示：{hint.strip() or '（无）'}",
            "",
            "已有 Markdown 笔记（请在保留事实的基础上重新蒸馏优化）：" if existing else "原始材料：",
            source_text.strip(),
        ]
        result = await self._get_agent().run("\n".join(prompt_lines))
        raw_output = _strip_code_fence(str(result.output or ""))
        if not raw_output.strip():
            raise ValueError("LLM 返回内容为空")
        return raw_output

    def _finalize_ai_markdown(
        self,
        raw_markdown: str,
        *,
        filename: str,
        hint: str,
        fallback_title: str,
        existing_meta: dict[str, Any] | None = None,
    ) -> str:
        meta, body = split_frontmatter(raw_markdown)
        if not body.strip() and meta:
            # 模型只返回了 frontmatter 没正文，视为无效输出
            raise ValueError("LLM 返回内容缺少正文")
        if not meta and not body.strip():
            raise ValueError("LLM 返回内容为空")
        base = dict(existing_meta or {})
        base.update({k: v for k, v in meta.items() if v not in (None, "")})
        normalized = normalize_metadata(base, fallback_title=fallback_title)
        normalized["title"] = normalized["title"] or fallback_title
        normalized["summary"] = normalized["summary"] or _derive_summary(body)
        if not normalized["tags"]:
            normalized["tags"] = _derive_tags(hint)
        normalized["source_filename"] = (
            normalized["source_filename"] or str(base.get("source_filename") or "") or filename
        )
        normalized["ai_extracted"] = True
        normalized["updated_at"] = _now_iso()
        if not body.strip():
            # 无正文时整体当作正文处理
            body = raw_markdown
        return render_frontmatter(normalized, body)

    async def extract_to_markdown(
        self,
        filename: str,
        raw_bytes: bytes | None = None,
        raw_text: str | None = None,
        hint: str = "",
        use_ai: bool = True,
    ) -> tuple[str, str]:
        """提取材料并转换为 AI-Ready Markdown，返回 (建议文件名.md, Markdown 内容)。"""
        text = self.extract_text(filename, raw_bytes=raw_bytes, raw_text=raw_text)
        if not text.strip():
            raise ValueError("未能从材料中提取到文本内容")
        slug = _slugify_filename(filename, hint)
        title = _default_title(filename, hint)

        if use_ai and not self._is_mock():
            try:
                raw_md = await self._ai_distill(
                    text,
                    filename=filename,
                    hint=hint,
                    title=title,
                )
                markdown = self._finalize_ai_markdown(
                    raw_md,
                    filename=filename,
                    hint=hint,
                    fallback_title=title,
                )
                return slug, markdown
            except Exception:  # noqa: BLE001 - LLM 失败时优雅降级到确定性提取
                pass

        return slug, deterministic_markdown(text, filename=filename, hint=hint)

    async def refine_markdown(
        self,
        existing_md: str,
        hint: str = "",
        filename: str = "",
    ) -> str:
        """用 AI 重新蒸馏已有 Markdown 笔记；无 AI 或失败时返回原文。"""
        if self._is_mock():
            return existing_md
        meta, body = split_frontmatter(existing_md)
        source_text = body.strip() or existing_md.strip()
        if not source_text:
            return existing_md
        title = str(meta.get("title") or "").strip() or _default_title(filename, hint)
        try:
            raw_md = await self._ai_distill(
                source_text,
                filename=filename,
                hint=hint,
                title=title,
                existing=True,
            )
            return self._finalize_ai_markdown(
                raw_md,
                filename=filename,
                hint=hint,
                fallback_title=title,
                existing_meta=meta,
            )
        except Exception:  # noqa: BLE001
            return existing_md
