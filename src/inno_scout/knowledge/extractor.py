from __future__ import annotations

import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from inno_scout.ai import ModelConfig, ModelConfigStore, build_chat_model
from inno_scout.config import AppSettings
from inno_scout.engines import ClaudeCodeEngine, CodexEngine, create_cli_engine
from inno_scout.knowledge.store import (
    normalize_metadata,
    render_frontmatter,
    split_frontmatter,
)

logger = logging.getLogger(__name__)

# 知识蒸馏（AI 分析 / 提取 / 重新提炼）统一引擎优先级：codex -> claude_code -> builtin -> deterministic
DEFAULT_DISTILL_ENGINE_ORDER: tuple[str, ...] = ("codex", "claude_code", "builtin")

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


def is_supported_filename(filename: str) -> bool:
    """判断文件名后缀是否属于可转换为 Markdown 的受支持格式。"""
    suffix = Path(filename or "").suffix.lower()
    return bool(suffix) and suffix in SUPPORTED_SUFFIXES


def _unsupported_format_error(filename: str) -> ValueError:
    suffix = Path(filename or "").suffix.lower()
    return ValueError(f"不支持该文件格式 ({suffix or '未知'})，仅支持可转换为 Markdown 的文档")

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


def resolve_model_config(
    settings: AppSettings,
    model_config: ModelConfig | None = None,
) -> ModelConfig:
    """解析统一模型配置（显式注入优先，否则读取 SQLite + .env 回退）。"""
    if model_config is not None:
        return model_config
    return ModelConfigStore(settings.state_db_path).resolve(settings)


def _apply_model_config(settings: AppSettings, cfg: ModelConfig) -> AppSettings:
    """把统一模型配置叠加到 AppSettings（builtin / codex / claude_code 共用）。"""
    return settings.model_copy(
        update={
            "llm_base_url": cfg.openai_base_url.strip() or settings.llm_base_url,
            "llm_api_key": cfg.openai_api_key.strip() or settings.llm_api_key,
            "llm_model": cfg.openai_model.strip() or settings.llm_model,
            "codex_model": cfg.openai_model.strip() or settings.codex_model,
            "claude_model": cfg.effective_anthropic_model or settings.claude_model,
        }
    )


def resolve_distill_candidates(
    settings: AppSettings,
    model_config: ModelConfig | None = None,
) -> list[str]:
    """按 codex -> claude_code -> builtin 的严格优先级返回可用蒸馏引擎列表。"""
    cfg = resolve_model_config(settings, model_config)
    candidates: list[str] = []
    for kind in DEFAULT_DISTILL_ENGINE_ORDER:
        if kind == "codex":
            has_credentials = bool(
                cfg.openai_api_key.strip() or os.environ.get("OPENAI_API_KEY", "").strip()
            )
            if has_credentials and CodexEngine().resolve_binary():
                candidates.append(kind)
        elif kind == "claude_code":
            has_token = bool(cfg.effective_anthropic_token)
            has_endpoint = bool(
                cfg.anthropic_base_url.strip()
                or os.environ.get("ANTHROPIC_BASE_URL", "").strip()
                or os.environ.get("ANTHROPIC_AUTH_TOKEN", "").strip()
            )
            if has_token and has_endpoint and ClaudeCodeEngine().resolve_binary():
                candidates.append(kind)
        elif kind == "builtin":
            if bool(cfg.openai_api_key.strip() or settings.llm_api_key.strip()):
                candidates.append(kind)
    return candidates


async def _run_cli_distill(
    engine_kind: str,
    system_prompt: str,
    user_prompt: str,
    *,
    cfg: ModelConfig,
    settings: AppSettings,
    source_text: str,
) -> str:
    """用 CLI 引擎（codex / claude_code）执行一次 Markdown 蒸馏并返回原始文本。"""
    if engine_kind == "codex":
        model = cfg.openai_model.strip() or settings.codex_model.strip()
        base_url = cfg.openai_base_url.strip()
        api_key = cfg.openai_api_key.strip() or os.environ.get("OPENAI_API_KEY", "").strip()
        wire_api = cfg.codex_wire_api
    elif engine_kind == "claude_code":
        model = cfg.effective_anthropic_model or settings.claude_model.strip()
        base_url = cfg.anthropic_base_url.strip()
        api_key = cfg.effective_anthropic_token or os.environ.get(
            "ANTHROPIC_AUTH_TOKEN", ""
        ).strip()
        wire_api = "responses"
    else:
        raise ValueError(f"不支持的 CLI 蒸馏引擎: {engine_kind}")

    cli_engine = create_cli_engine(
        engine_kind,
        model=model,
        timeout_seconds=min(float(settings.engine_timeout_seconds), 180.0),
        base_url=base_url,
        api_key=api_key,
        wire_api=wire_api,
    )
    prompt = f"{system_prompt.strip()}\n\n{user_prompt.strip()}"
    with tempfile.TemporaryDirectory(prefix=f"inno-scout-distill-{engine_kind}-") as tmp_dir:
        workspace = Path(tmp_dir)
        (workspace / "SOURCE.md").write_text(source_text, encoding="utf-8")
        result = await cli_engine.run(
            prompt=prompt,
            workspace=workspace,
            timeout_seconds=min(float(settings.engine_timeout_seconds), 180.0),
        )
    if not result.ok:
        raise ValueError(result.error or f"{engine_kind} 引擎执行失败")
    output = _strip_code_fence(result.raw_text)
    if not output.strip():
        raise ValueError(f"{engine_kind} 引擎返回内容为空")
    return output.strip()


async def _run_distill_cascade(
    *,
    candidates: list[str],
    system_prompt: str,
    user_prompt: str,
    cfg: ModelConfig,
    settings: AppSettings,
    source_text: str,
    builtin_runner: Callable[[], Awaitable[str]],
    label: str,
) -> tuple[str, str]:
    """依次尝试候选引擎，首个返回非空 Markdown 的引擎胜出；全部失败返回 ("", "deterministic")。"""
    for kind in candidates:
        try:
            if kind == "builtin":
                output = _strip_code_fence(await builtin_runner())
            else:
                output = await _run_cli_distill(
                    kind,
                    system_prompt,
                    user_prompt,
                    cfg=cfg,
                    settings=settings,
                    source_text=source_text,
                )
            if output.strip():
                return output.strip(), kind
            raise ValueError(f"{kind} 引擎返回内容为空")
        except Exception as exc:  # noqa: BLE001 - 单引擎失败时级联降级到下一个引擎
            logger.warning("知识蒸馏引擎 %s 失败（%s），尝试下一个候选: %s", kind, label, exc)
    return "", "deterministic"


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


DESCRIPTION_MIN_CHARS = 20
DESCRIPTION_MAX_CHARS = 80

_DESC_HEADING_RE = re.compile(r"^\s*##\s*文件描述\s*$", re.MULTILINE)
_H2_HEADING_RE = re.compile(r"^\s*##\s+", re.MULTILINE)
_DESC_BREAK_RE = re.compile(r"[。！？；.!?;，,、]")


def _clean_description_text(text: str) -> str:
    """清理描述文本中的 Markdown 标记与换行，得到单行纯文本。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    raw = re.sub(r"[*_`>]+", "", raw)
    cleaned: list[str] = []
    for line in raw.splitlines():
        item = line.strip()
        if not item:
            continue
        item = re.sub(r"^(?:[-*+•]|\d+[.、)）])\s*", "", item).strip()
        item = item.strip("\"'“”‘’ ")
        if item:
            cleaned.append(item)
    return re.sub(r"\s+", " ", " ".join(cleaned)).strip()


def _truncate_description(text: str, *, max_len: int = DESCRIPTION_MAX_CHARS) -> str:
    """把描述干净地截断到不超过 max_len（优先断在标点/词边界，避免生硬截断）。"""
    clean = text.strip()
    if len(clean) <= max_len:
        return clean
    head = clean[: max_len - 1]  # 为省略号预留 1 个字符
    min_cut = int(max_len * 0.5)
    cut = 0
    for match in _DESC_BREAK_RE.finditer(head):
        if match.end() >= min_cut:
            cut = match.end()
    if not cut:
        space = head.rfind(" ")
        if space >= min_cut:
            cut = space
    if not cut:
        cut = len(head)
    truncated = head[:cut].rstrip(" \t，,、；;：:").rstrip("。！？.!?")
    if not truncated:
        truncated = head.rstrip()
    return f"{truncated}…"


def _pad_description(text: str, *, title: str = "") -> str:
    """确保描述落在 20-80 字符区间内。"""
    clean = text.strip()
    if not clean:
        clean = f"{title.strip()}知识库参考文档" if title.strip() else "知识库参考文档"
    if len(clean) < DESCRIPTION_MIN_CHARS and title.strip() and not clean.startswith(title.strip()):
        clean = f"{title.strip()}：{clean}"
    if len(clean) < DESCRIPTION_MIN_CHARS:
        clean = clean.rstrip("。！？.!?；;，, ") + "，供 AI Agent 按需检索与参考。"
    if len(clean) < DESCRIPTION_MIN_CHARS:
        clean = clean + "（知识库参考文档）"
    return _truncate_description(clean)


def _derive_description_from_text(fallback_text: str, title: str = "") -> str:
    """从原文 + 标题确定性派生一条 20-80 字描述。"""
    _meta, body = split_frontmatter(fallback_text or "")
    text = body.strip() or (fallback_text or "").strip()
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("```", "|", "---")):
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^(?:[-*+•]|\d+[.、)）])\s*", "", line).strip()
        if len(line) >= 4:
            lines.append(line)
        if len(lines) >= 3:
            break
    base = _clean_description_text(" ".join(lines))
    if not base:
        return _pad_description("", title=title)
    clean_title = title.strip()
    combined = (
        f"{clean_title}：{base}"
        if clean_title and not base.startswith(clean_title)
        else base
    )
    return _pad_description(_truncate_description(combined), title=clean_title)


def normalize_short_description(
    text: str,
    fallback_text: str = "",
    title: str = "",
) -> str:
    """把任意候选描述规整为干净的 20-80 字描述；候选为空时从原文确定性派生。"""
    clean = _clean_description_text(text)
    if clean:
        return _pad_description(_truncate_description(clean), title=title)
    return _derive_description_from_text(fallback_text, title)


def extract_short_description(
    analysis_md: str,
    fallback_text: str = "",
    title: str = "",
) -> str:
    """解析 AI 分析中的 `## 文件描述` 章节为 20-80 字描述；缺失时从原文确定性派生。"""
    section = ""
    source = analysis_md or ""
    match = _DESC_HEADING_RE.search(source)
    if match:
        rest = source[match.end() :]
        next_heading = _H2_HEADING_RE.search(rest)
        section = rest[: next_heading.start()] if next_heading else rest
    parsed = _clean_description_text(section)
    if parsed:
        return _pad_description(_truncate_description(parsed), title=title)
    return normalize_short_description("", fallback_text=fallback_text, title=title)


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


def deterministic_ai_analysis(
    text: str,
    *,
    filename: str = "",
    title: str = "",
    hint: str = "",
) -> str:
    """无 LLM 时的确定性 AI 分析兜底（仍输出完整五段式分析结构）。"""
    clean_text = (text or "").strip()
    points = _derive_key_points(clean_text, limit=8)
    entities = _extract_entities(clean_text, limit=12)
    rules = _extract_rules(clean_text, limit=8)
    description = extract_short_description(
        "",
        fallback_text=clean_text,
        title=title or _default_title(filename),
    )

    lines: list[str] = ["## 文件描述", "", description, "", "## 核心要点摘要", ""]
    if points:
        lines.extend(f"- {point}" for point in points)
    else:
        lines.append("- 原文内容较短，暂无额外要点提炼。")

    lines.extend(["", "## 关键实体与参数", ""])
    if entities:
        lines.extend(f"- {item}" for item in entities)
    else:
        lines.append("- 原文未出现明显的结构化实体与参数。")

    lines.extend(["", "## 规则、风险与约束", ""])
    if rules:
        lines.extend(f"- {item}" for item in rules)
    else:
        lines.append("- 原文未显式声明规则与约束，请以「原文件提取全文」为准。")

    lines.extend(["", "## AI 调用与检索指引", ""])
    lines.append(f"- 来源文件：{filename or '（未知）'}")
    if title:
        lines.append(f"- 文档标题：{title}")
    if hint.strip():
        lines.append(f"- 用户提示：{hint.strip()}")
    keywords = _derive_tags(hint)
    if title:
        keywords.insert(0, title)
    if keywords:
        lines.append(f"- 检索关键词：{'、'.join(keywords[:8])}")
    lines.append("- 使用建议：优先阅读本分析获取要点；需要完整细节、原文引用或精确参数时，检索「原文件提取全文」。")
    lines.append("- 注意：本分析为自动生成，涉及关键决策或高风险操作时请核对原文件。")
    return "\n".join(lines).strip()


_ENTITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://[^\s)\]}>，。；;\"']+"),
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    re.compile(r"`([^`\n]{1,80})`"),
    re.compile(r"(?<![\w/])(?:/[A-Za-z0-9_.-]+){1,}/?"),
    re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)+\b"),
    re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|GB|MB|KB|ms|s|天|年|个月|小时|分钟|元|万元|次|个)"),
)

_RULE_LINE_RE = re.compile(
    r"(禁止|不得|必须|应当|应|须|红线|风险|约束|注意|限制|要求|合规|责任|"
    r"must|never|shall|should|required|do not|don't|prohibit|forbid)",
    re.IGNORECASE,
)


def _extract_entities(text: str, limit: int = 12) -> list[str]:
    results: list[str] = []
    seen: set[str] = set()
    for pattern in _ENTITY_PATTERNS:
        for match in pattern.finditer(text):
            value = (match.group(1) if match.groups() else match.group(0)).strip()
            if len(value) < 2 or value in seen:
                continue
            seen.add(value)
            results.append(value)
            if len(results) >= limit:
                return results
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "|", "---")):
            continue
        if "：" in line or ":" in line:
            sep = "：" if "：" in line else ":"
            key = line.split(sep, 1)[0].strip()
            if 2 <= len(key) <= 40 and key not in seen:
                seen.add(key)
                results.append(line[:120])
                if len(results) >= limit:
                    return results
    return results


def _extract_rules(text: str, limit: int = 8) -> list[str]:
    results: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("---", "|")) or line.startswith("#"):
            continue
        if "AI 调用与检索指引" in line or "原文件提取全文" in line:
            continue
        if _RULE_LINE_RE.search(line):
            cleaned = re.sub(r"^[-*+•]\s*", "", line).strip()
            if 4 <= len(cleaned) <= 220 and cleaned not in seen:
                seen.add(cleaned)
                results.append(cleaned)
                if len(results) >= limit:
                    break
    return results


def _extract_original_text(raw_bytes: bytes, suffix: str) -> str:
    """把上传文件无损转换为原始 Markdown 正文（MarkItDown 优先）。"""
    if suffix in MARKITDOWN_SUFFIXES:
        text = KnowledgeExtractor._convert_with_markitdown(raw_bytes, suffix)
        if text:
            return text
        if suffix == ".docx":
            return KnowledgeExtractor._extract_docx_bytes(raw_bytes)
        if suffix == ".pdf":
            return KnowledgeExtractor._extract_pdf(raw_bytes)
        if suffix in {".html", ".htm"}:
            return _strip_word_html(raw_bytes)
        return ""
    if suffix == ".doc":
        return KnowledgeExtractor._extract_doc_bytes(raw_bytes)
    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw_bytes.decode("utf-8", errors="replace")


def convert_to_original_markdown(
    filename: str,
    raw_bytes: bytes | None,
    raw_text: str | None,
) -> tuple[str, str]:
    """文件 -> 原始 Markdown（仅加 frontmatter，不做 AI 改写），返回 (建议文件名.md, 内容)。"""
    filename = filename or ""
    suffix = Path(filename).suffix.lower()
    if raw_bytes is None and (raw_text is None or raw_text == ""):
        raise ValueError("raw_bytes 与 raw_text 不能同时为空")
    if raw_bytes is not None:
        if not is_supported_filename(filename):
            raise _unsupported_format_error(filename)
        text = _extract_original_text(raw_bytes, suffix)
    else:
        text = raw_text or ""
    if not text.strip():
        raise ValueError("未能从材料中提取到文本内容")

    title = _default_title(filename)
    body = text.strip()
    if suffix in {".md", ".markdown"}:
        existing_meta, existing_body = split_frontmatter(text)
        if existing_body.strip():
            body = existing_body.strip()
        meta_title = str(existing_meta.get("title") or "").strip()
        if meta_title:
            title = meta_title
    meta: dict[str, Any] = {
        "title": title,
        "source_filename": filename,
        "ai_extracted": False,
        "updated_at": _now_iso(),
    }
    return _slugify_filename(filename), render_frontmatter(meta, body)


AI_ANALYSIS_SYSTEM_PROMPT = """你是一名企业知识库分析专家，负责为 AI Agent 与人工复核提炼一份结构化的「AI 分析」文档。

输出要求（严格遵守）：
1. 只输出 Markdown 正文，不要输出 YAML frontmatter、额外解释或代码围栏；
2. 必须依次包含以下五个二级标题章节：
   - ## 文件描述：用一句简洁中文（严格 20-80 个字符）概括「这是什么文档、包含什么核心信息、Agent 在什么场景下应该读取它」，供 Agent 快速判断是否需要深入阅读；不要换行、不要列多个要点
   - ## 核心要点摘要
   - ## 关键实体与参数
   - ## 规则、风险与约束
   - ## AI 调用与检索指引
3. 使用简洁的 Markdown 列表表达，忠实于原文事实、数值、配置项与专有名词，不臆造、不遗漏关键约束；
4. 「AI 调用与检索指引」需说明该文档适合被 AI 在什么场景引用、检索哪些关键词、以及调用时需注意的边界。"""


async def _llm_ai_analysis(
    source_text: str,
    *,
    filename: str,
    title: str,
    hint: str,
    settings: AppSettings,
) -> str:
    from pydantic_ai import Agent

    chat_model = build_chat_model(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )
    agent = Agent(
        model=chat_model,
        output_type=str,
        instructions=AI_ANALYSIS_SYSTEM_PROMPT,
        retries=1,
        model_settings={"temperature": 0.2},
    )
    prompt_lines = [
        f"来源文件名：{filename or '(未知)'}",
        f"文档标题：{title}",
        f"用户提示：{hint.strip() or '（无）'}",
        "",
        "原始 Markdown 全文：",
        source_text.strip(),
    ]
    result = await agent.run("\n".join(prompt_lines))
    raw_output = _strip_code_fence(str(result.output or ""))
    _llm_meta, llm_body = split_frontmatter(raw_output)
    if _llm_meta and llm_body.strip():
        raw_output = llm_body.strip()
    if not raw_output.strip():
        raise ValueError("LLM 返回内容为空")
    return raw_output.strip()


def _ai_analysis_user_prompt(
    *,
    filename: str,
    title: str,
    hint: str,
    source_text: str,
) -> str:
    return "\n".join(
        [
            f"来源文件名：{filename or '(未知)'}",
            f"文档标题：{title}",
            f"用户提示：{hint.strip() or '（无）'}",
            "",
            "原始 Markdown 全文：",
            source_text.strip(),
        ]
    )


async def generate_ai_analysis_with_engine(
    filename: str,
    original_md: str,
    hint: str = "",
    *,
    settings: AppSettings | None = None,
    mock_ai: bool = False,
    model_config: ModelConfig | None = None,
) -> tuple[str, str]:
    """生成结构化 AI 分析，返回 (markdown, engine_used)。

    引擎优先级：codex -> claude_code -> builtin(PydanticAI) -> deterministic。
    """
    meta, body = split_frontmatter(original_md or "")
    source_text = body.strip() or (original_md or "").strip()
    if not source_text:
        raise ValueError("笔记内容为空，无法生成 AI 分析")
    title = str(meta.get("title") or "").strip() or _default_title(filename)

    current = settings or AppSettings()
    if mock_ai or bool(getattr(current, "mock_ai", False)):
        return (
            deterministic_ai_analysis(source_text, filename=filename, title=title, hint=hint),
            "deterministic",
        )

    cfg = resolve_model_config(current, model_config)
    effective = _apply_model_config(current, cfg)
    candidates = resolve_distill_candidates(current, cfg)
    user_prompt = _ai_analysis_user_prompt(
        filename=filename, title=title, hint=hint, source_text=source_text
    )

    async def _builtin() -> str:
        return await _llm_ai_analysis(
            source_text,
            filename=filename,
            title=title,
            hint=hint,
            settings=effective,
        )

    output, engine = await _run_distill_cascade(
        candidates=candidates,
        system_prompt=AI_ANALYSIS_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        cfg=cfg,
        settings=current,
        source_text=source_text,
        builtin_runner=_builtin,
        label="ai_analysis",
    )
    if output:
        return output, engine
    return (
        deterministic_ai_analysis(source_text, filename=filename, title=title, hint=hint),
        "deterministic",
    )


async def generate_ai_analysis(
    filename: str,
    original_md: str,
    hint: str = "",
    *,
    settings: AppSettings | None = None,
    mock_ai: bool = False,
    model_config: ModelConfig | None = None,
) -> str:
    """为原始 Markdown 生成结构化 AI 分析；未配置引擎时使用确定性兜底。"""
    markdown, _engine = await generate_ai_analysis_with_engine(
        filename,
        original_md,
        hint,
        settings=settings,
        mock_ai=mock_ai,
        model_config=model_config,
    )
    return markdown


class KnowledgeExtractor:
    """把上传的原始材料（Word / PDF / 纯文本）提取并蒸馏为 AI-Ready Markdown。"""

    def __init__(
        self,
        settings: AppSettings,
        *,
        mock_ai: bool = False,
        settings_provider: Callable[[], AppSettings] | None = None,
        model_config: ModelConfig | None = None,
    ) -> None:
        self.settings = settings
        self.mock_ai = mock_ai
        self._settings_provider = settings_provider
        self._model_config = model_config
        self._agent: Any = None
        self._agent_key: tuple[str, str, str, float] | None = None

    def _effective_settings(self) -> AppSettings:
        if self._settings_provider is not None:
            try:
                current = self._settings_provider()
            except Exception:  # noqa: BLE001 - 动态解析失败时回退到初始配置
                current = self.settings
        else:
            current = self.settings
        if self._model_config is not None:
            current = _apply_model_config(current, self._model_config)
        return current

    def _resolve_model_config(self, settings: AppSettings) -> ModelConfig:
        return resolve_model_config(settings, self._model_config)

    def _is_mock(self, settings: AppSettings | None = None) -> bool:
        current = settings or self._effective_settings()
        return self.mock_ai or bool(getattr(current, "mock_ai", False))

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
        if not is_supported_filename(filename):
            raise _unsupported_format_error(filename)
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
        user_prompt = "\n".join(prompt_lines)
        current = self._effective_settings()
        cfg = self._resolve_model_config(current)
        candidates = resolve_distill_candidates(current, cfg)

        async def _builtin() -> str:
            result = await self._get_agent().run(user_prompt)
            return str(result.output or "")

        output, _engine = await _run_distill_cascade(
            candidates=candidates,
            system_prompt=KNOWLEDGE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            cfg=cfg,
            settings=current,
            source_text=source_text,
            builtin_runner=_builtin,
            label="extract_refine",
        )
        if not output:
            raise RuntimeError("没有可用的知识蒸馏引擎（codex / claude_code / builtin 均不可用或失败）")
        return output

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
