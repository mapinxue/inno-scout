from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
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

# 交给 Microsoft MarkItDown 做高保真 -> Markdown 转换的富文档格式
MARKITDOWN_SUFFIXES = {
    ".docx",
    ".pdf",
    ".xlsx",
    ".xls",
    ".pptx",
    ".html",
    ".htm",
}

SUPPORTED_SUFFIXES = {".doc", *MARKITDOWN_SUFFIXES, *PLAIN_TEXT_SUFFIXES}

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
5. 表格、清单与代码片段用标准 Markdown 表达，便于检索与引用；
6. 若原始材料已是 Markdown（包含标题、表格、列表、代码块），必须保留其层级结构与表格内容，不得压平或省略关键数据。"""


_RTF_SKIP_DESTINATIONS = {
    "fonttbl",
    "colortbl",
    "stylesheet",
    "info",
    "pict",
    "header",
    "footer",
    "headerl",
    "headerr",
    "headerf",
    "footerl",
    "footerr",
    "footerf",
    "listtable",
    "listoverridetable",
    "rsidtbl",
    "generator",
    "xmlnstbl",
    "themedata",
    "colorschememapping",
    "latentstyles",
    "datastore",
    "filetbl",
    "revtbl",
    "mmathPr",
    "fldinst",
    "ftnsep",
    "ftnsepc",
    "aftnsep",
    "aftnsepc",
}

_RTF_BREAK_WORDS = {"par", "line", "row", "sect", "page"}
_RTF_READABLE_RE = re.compile(
    r"(?:[ -~\t]|[\u00a0-\u024f\u2000-\u206f\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]){4,}"
)
_HTML_BLOCK_TAGS = {
    "p",
    "div",
    "br",
    "tr",
    "li",
    "table",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}


def _strip_rtf(raw: bytes) -> str:
    """Best-effort pure-Python RTF to plain text conversion."""
    text = raw.decode("latin-1", errors="replace")
    out: list[str] = []
    stack: list[bool] = []
    skip = False
    uc_skip = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            stack.append(skip)
            i += 1
            if text.startswith("\\*", i):
                skip = True
                i += 2
            continue
        if ch == "}":
            skip = stack.pop() if stack else False
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                break
            nxt = text[i + 1]
            if nxt in "\\{}":
                if not skip:
                    if uc_skip:
                        uc_skip -= 1
                    else:
                        out.append(nxt)
                i += 2
                continue
            if nxt == "'":
                hex_part = text[i + 2 : i + 4]
                try:
                    byte_val = int(hex_part, 16)
                except ValueError:
                    i += 2
                    continue
                if not skip:
                    if uc_skip:
                        uc_skip -= 1
                    else:
                        out.append(bytes([byte_val]).decode("cp1252", errors="replace"))
                i += 4
                continue
            if nxt == "*":
                skip = True
                i += 2
                continue
            j = i + 2
            while j < n and text[j].isalpha():
                j += 1
            word = text[i + 1 : j]
            k = j
            if k < n and (text[k] in "-0123456789"):
                if text[k] == "-":
                    k += 1
                while k < n and text[k].isdigit():
                    k += 1
            param_str = text[j:k]
            param: int | None = None
            if param_str not in ("", "-"):
                try:
                    param = int(param_str)
                except ValueError:
                    param = None
            if k < n and text[k] == " ":
                k += 1
            i = k
            if word in _RTF_SKIP_DESTINATIONS:
                skip = True
                continue
            if skip:
                continue
            if word in _RTF_BREAK_WORDS:
                out.append("\n")
            elif word == "tab":
                out.append("\t")
            elif word == "u" and param is not None:
                code = param if param >= 0 else param + 65536
                out.append(chr(code))
                uc_skip = 1
            continue
        if not skip:
            if ch in "\r\n":
                pass
            elif uc_skip:
                uc_skip -= 1
            else:
                out.append(ch)
        i += 1
    result = "".join(out).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in result.split("\n")]
    return "\n".join(line for line in lines if line).strip()


class _HTMLTextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style"}:
            self._skip_depth += 1
        elif tag in _HTML_BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style"}:
            if self._skip_depth:
                self._skip_depth -= 1
        elif tag in _HTML_BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def _strip_word_html(raw: bytes) -> str:
    """Best-effort text extraction from HTML/XML Word documents."""
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        decoded = raw.decode("cp1252", errors="replace")
    collector = _HTMLTextCollector()
    try:
        collector.feed(decoded)
        collector.close()
    except Exception:  # noqa: BLE001 - 容错：残缺 HTML 仍尽量返回已收集文本
        pass
    result = "".join(collector.parts)
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in result.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _extract_readable_runs(raw: bytes) -> str:
    """从 OLE2 二进制流中抢救可读文本（UTF-16LE 与 8-bit 编码）。"""
    runs: list[str] = []
    seen: set[str] = set()

    def _collect(candidate: str) -> None:
        for match in _RTF_READABLE_RE.finditer(candidate):
            run = re.sub(r"[ \t]+", " ", match.group(0)).strip()
            if len(run) < 4 or run in seen:
                continue
            letters = sum(1 for ch in run if ch.isalpha() or "\u4e00" <= ch <= "\u9fff")
            if letters < 2:
                continue
            seen.add(run)
            runs.append(run)

    _collect(raw.decode("latin-1", errors="replace"))
    for offset in (0, 1):
        chunk = raw[offset:]
        if len(chunk) % 2:
            chunk = chunk[:-1]
        _collect(chunk.decode("utf-16-le", errors="ignore"))
    return "\n".join(runs).strip()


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
        if suffix in MARKITDOWN_SUFFIXES:
            text = self._convert_with_markitdown(raw_bytes, suffix)
            if text:
                return text
            if suffix == ".docx":
                return self._extract_docx_bytes(raw_bytes)
            if suffix == ".pdf":
                return self._extract_pdf(raw_bytes)
            if suffix in {".html", ".htm"}:
                return _strip_word_html(raw_bytes)
            return ""
        if suffix == ".doc":
            return self._extract_doc_bytes(raw_bytes)
        return raw_bytes.decode("utf-8", errors="replace")

    @staticmethod
    def _convert_with_markitdown(raw_bytes: bytes, suffix: str) -> str:
        """用 Microsoft MarkItDown 把文档字节转为 Markdown（失败时返回空串由调用方兜底）。"""
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(raw_bytes)
                tmp_path = tmp.name
            from markitdown import MarkItDown

            result = MarkItDown(enable_plugins=False).convert(tmp_path)
            return (result.text_content or "").strip()
        except Exception:  # noqa: BLE001 - 转换失败由调用方优雅降级
            return ""
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    @staticmethod
    def _extract_docx_bytes(raw_bytes: bytes) -> str:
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
    def _run_doc_tool(
        cmd: list[str],
        *,
        timeout: float = 30.0,
        env: dict[str, str] | None = None,
    ) -> str:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout,
                env=env,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        if proc.returncode != 0:
            return ""
        return proc.stdout.decode("utf-8", errors="replace").strip()

    @classmethod
    def _convert_docx_bytes_to_markdown(cls, docx_bytes: bytes) -> str:
        text = cls._convert_with_markitdown(docx_bytes, ".docx")
        if text:
            return text
        try:
            return cls._extract_docx_bytes(docx_bytes)
        except Exception:  # noqa: BLE001
            return ""

    @classmethod
    def _convert_legacy_to_docx_markdown(cls, raw_bytes: bytes, source_suffix: str) -> str:
        """无损预转换：LibreOffice (`soffice`) / macOS `textutil` 把 .doc/.rtf 转成 .docx 再走 MarkItDown。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            src_path = tmp_path / f"input{source_suffix}"
            src_path.write_bytes(raw_bytes)
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            docx_path = out_dir / "input.docx"

            soffice = shutil.which("soffice") or shutil.which("libreoffice")
            if soffice:
                env = dict(os.environ)
                env.setdefault("HOME", tmp_dir)
                try:
                    subprocess.run(
                        [
                            soffice,
                            "--headless",
                            "--norestore",
                            "--convert-to",
                            "docx",
                            "--outdir",
                            str(out_dir),
                            str(src_path),
                        ],
                        capture_output=True,
                        timeout=60,
                        env=env,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
                if docx_path.is_file():
                    text = cls._convert_docx_bytes_to_markdown(docx_path.read_bytes())
                    if text:
                        return text
                    docx_path.unlink(missing_ok=True)

            textutil = shutil.which("textutil")
            if textutil:
                try:
                    proc = subprocess.run(
                        [
                            textutil,
                            "-convert",
                            "docx",
                            "-output",
                            str(docx_path),
                            str(src_path),
                        ],
                        capture_output=True,
                        timeout=60,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    proc = None
                if proc is not None and proc.returncode == 0 and docx_path.is_file():
                    text = cls._convert_docx_bytes_to_markdown(docx_path.read_bytes())
                    if text:
                        return text
        return ""

    @classmethod
    def _extract_doc_bytes(cls, raw_bytes: bytes) -> str:
        stripped = raw_bytes.lstrip(b"\xef\xbb\xbf \t\r\n")
        if stripped.startswith(b"PK\x03\x04"):
            # 实际是 .docx 但被误命名为 .doc
            text = cls._convert_docx_bytes_to_markdown(raw_bytes)
            if text:
                return text
        if stripped.startswith(b"{\\rtf"):
            text = cls._convert_legacy_to_docx_markdown(raw_bytes, ".rtf")
            if text:
                return text
            text = _strip_rtf(raw_bytes)
            if text:
                return text
        head = stripped[:2048].lower()
        if head.startswith((b"<html", b"<?xml")) or b"<html" in head:
            text = cls._convert_with_markitdown(raw_bytes, ".html")
            if text:
                return text
            text = _strip_word_html(raw_bytes)
            if text:
                return text

        # 真正的二进制 OLE2 Word 97-2003：优先无损转 .docx -> MarkItDown
        text = cls._convert_legacy_to_docx_markdown(raw_bytes, ".doc")
        if text:
            return text

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            doc_path = tmp_path / "input.doc"
            doc_path.write_bytes(raw_bytes)

            if shutil.which("antiword"):
                text = cls._run_doc_tool(["antiword", "-m", "UTF-8.txt", str(doc_path)])
                if not text:
                    text = cls._run_doc_tool(["antiword", str(doc_path)])
                if text:
                    return text

            if shutil.which("textutil"):
                text = cls._run_doc_tool(["textutil", "-convert", "txt", "-stdout", str(doc_path)])
                if text:
                    return text

        text = _extract_readable_runs(raw_bytes)
        if text:
            return text
        raise ValueError(
            "无法从 .doc 文件中提取文本：文件可能已损坏或不是有效的 Word 97-2003 文档"
            "（可安装 libreoffice / antiword / textutil 以提升兼容性）"
        )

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
