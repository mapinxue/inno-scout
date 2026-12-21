from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from inno_scout.contracts.models import (
    ChapterNode,
    ContractIndex,
    DefinitionTerm,
    ParagraphNode,
    TableNode,
)

_HEADING_STYLE_RE = re.compile(r"^(heading|标题)\s*(\d+)?", re.IGNORECASE)
_CN_NUM = "一二三四五六七八九十百零〇两\\d"
_HEADING_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(rf"^第[{_CN_NUM}]+章"), 1),
    (re.compile(rf"^第[{_CN_NUM}]+节"), 2),
    (re.compile(rf"^第[{_CN_NUM}]+条"), 3),
    (re.compile(rf"^[{_CN_NUM}]+[、.．]"), 3),
    (re.compile(r"^\d+(?:\.\d+){0,3}[\s、.．]"), 4),
]
_DEF_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"[“\"]([^”\"]{1,30})[”\"]\s*(?:是指|系指|指|意为|means)"),
    re.compile(r"[（(]\s*(?:以下|下)?简称[“\"]([^”\"]{1,30})[”\"]\s*[)）]"),
    re.compile(r"[“\"]([^”\"]{1,30})[”\"]\s*(?:包括|包含)"),
]


def detect_heading(text: str, style_name: str = "") -> tuple[bool, int]:
    """确定性标题识别：优先 Word 标题样式，其次中文条款编号前缀。"""
    match = _HEADING_STYLE_RE.match((style_name or "").strip())
    if match:
        level = int(match.group(2)) if match.group(2) else 1
        return True, max(1, min(level, 6))
    stripped = (text or "").strip()
    if 0 < len(stripped) <= 60 and "。" not in stripped:
        for pattern, level in _HEADING_PATTERNS:
            if pattern.match(stripped):
                return True, level
    return False, 0


def _iter_docx_blocks(container: Any) -> Iterator[tuple[str, Any]]:
    """按文档顺序遍历正文块（段落 / 表格），并展开 sdt 内容控件。"""
    from docx.oxml.ns import qn

    for child in list(container):
        tag = child.tag
        if tag.endswith("}p"):
            yield ("p", child)
        elif tag.endswith("}tbl"):
            yield ("tbl", child)
        elif tag.endswith("}sdt"):
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                yield from _iter_docx_blocks(content)


def _iter_table_cells(table: Any) -> Iterator[tuple[int, int, Any]]:
    """遍历表格中的唯一单元格（合并单元格会重复出现，这里按 tc 去重）。

    注意：必须持有 tc 元素的强引用再比较身份——lxml 的代理对象被回收后
    id() 会被复用，单独用 id(cell._tc) 去重会误杀后面的单元格。
    """
    seen_tcs: list[Any] = []
    for row_index, row in enumerate(table.rows):
        for col_index, cell in enumerate(row.cells):
            tc = cell._tc
            if any(tc is prev for prev in seen_tcs):
                continue
            seen_tcs.append(tc)
            yield row_index, col_index, cell


def _build_chapters(paragraphs: list[ParagraphNode]) -> list[ChapterNode]:
    roots: list[ChapterNode] = []
    stack: list[ChapterNode] = []
    for paragraph in paragraphs:
        if not paragraph.is_heading:
            continue
        node = ChapterNode(
            id="",
            title=paragraph.text,
            level=paragraph.heading_level or 1,
            paragraph_id=paragraph.id,
        )
        while stack and stack[-1].level >= node.level:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)

    counter = 0

    def _assign(nodes: list[ChapterNode]) -> None:
        nonlocal counter
        for node in nodes:
            counter += 1
            node.id = f"C-{counter:03d}"
            _assign(node.children)

    _assign(roots)
    return roots


def _extract_definitions(paragraphs: list[ParagraphNode]) -> list[DefinitionTerm]:
    terms: list[DefinitionTerm] = []
    seen: set[str] = set()
    for paragraph in paragraphs:
        for pattern in _DEF_PATTERNS:
            for match in pattern.finditer(paragraph.text):
                term = (match.group(1) or "").strip()
                if not term or term in seen or len(term) > 24:
                    continue
                seen.add(term)
                terms.append(
                    DefinitionTerm(
                        term=term,
                        paragraph_id=paragraph.id,
                        text=paragraph.text[:240],
                    )
                )
    return terms[:80]


def parse_docx(data: bytes, filename: str = "") -> ContractIndex:
    """解析 .docx：正文段落 + 表格单元格统一编号为 P-xxx 锚点，并抽取章节树与术语。"""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    paragraphs: list[ParagraphNode] = []
    tables: list[TableNode] = []
    section_stack: list[tuple[int, str]] = []
    counter = 0
    table_counter = 0

    for kind, element in _iter_docx_blocks(doc.element.body):
        if kind == "p":
            para = Paragraph(element, doc)
            text = (para.text or "").strip()
            if not text:
                continue
            counter += 1
            style_name = ""
            try:
                style_name = para.style.name if para.style is not None else ""
            except Exception:  # noqa: BLE001
                style_name = ""
            is_heading, level = detect_heading(text, style_name or "")
            if is_heading:
                while section_stack and section_stack[-1][0] >= level:
                    section_stack.pop()
                section_stack.append((level, text))
            paragraphs.append(
                ParagraphNode(
                    id=f"P-{counter:03d}",
                    index=counter,
                    text=text,
                    style=style_name or "",
                    is_heading=is_heading,
                    heading_level=level,
                    section_path=[title for _, title in section_stack],
                    locator={"source": "docx", "block": "p"},
                )
            )
        else:
            table = Table(element, doc)
            table_counter += 1
            table_id = f"T-{table_counter:03d}"
            rows: list[list[str]] = []
            cell_para_ids: list[list[str]] = []
            for row_index, col_index, cell in _iter_table_cells(table):
                while len(rows) <= row_index:
                    rows.append([])
                    cell_para_ids.append([])
                cell_texts: list[str] = []
                cell_ids: list[str] = []
                for para in cell.paragraphs:
                    text = (para.text or "").strip()
                    if not text:
                        continue
                    counter += 1
                    paragraph_id = f"P-{counter:03d}"
                    cell_texts.append(text)
                    cell_ids.append(paragraph_id)
                    paragraphs.append(
                        ParagraphNode(
                            id=paragraph_id,
                            index=counter,
                            text=text,
                            style="TableCell",
                            section_path=[title for _, title in section_stack],
                            table_id=table_id,
                            locator={
                                "source": "docx",
                                "block": "tbl",
                                "table": table_counter - 1,
                                "row": row_index,
                                "col": col_index,
                            },
                        )
                    )
                rows[row_index].append("\n".join(cell_texts))
                cell_para_ids[row_index].append(",".join(cell_ids))
            tables.append(
                TableNode(id=table_id, index=table_counter, rows=rows, cell_paragraph_ids=cell_para_ids)
            )

    return ContractIndex(
        source_filename=filename,
        source_type="docx",
        paragraphs=paragraphs,
        tables=tables,
        chapters=_build_chapters(paragraphs),
        definitions=_extract_definitions(paragraphs),
        total_chars=sum(len(p.text) for p in paragraphs),
    )


def _index_from_lines(lines: list[tuple[str, str, str]], *, filename: str, source_type: str) -> ContractIndex:
    """把逐行文本（pdf / txt / md）组装成段落索引。lines: (anchor, text, locator_key)."""
    paragraphs: list[ParagraphNode] = []
    section_stack: list[tuple[int, str]] = []
    for anchor, text, _locator in lines:
        if not text.strip():
            continue
        index = len(paragraphs) + 1
        is_heading, level = detect_heading(text)
        if is_heading:
            while section_stack and section_stack[-1][0] >= level:
                section_stack.pop()
            section_stack.append((level, text))
        paragraphs.append(
            ParagraphNode(
                id=f"P-{index:03d}",
                index=index,
                text=text.strip(),
                is_heading=is_heading,
                heading_level=level,
                section_path=[title for _, title in section_stack],
                locator={"source": source_type, "anchor": anchor},
            )
        )
    return ContractIndex(
        source_filename=filename,
        source_type=source_type,
        paragraphs=paragraphs,
        chapters=_build_chapters(paragraphs),
        definitions=_extract_definitions(paragraphs),
        total_chars=sum(len(p.text) for p in paragraphs),
    )


def parse_pdf(data: bytes, filename: str = "") -> ContractIndex:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    lines: list[tuple[str, str, str]] = []
    for page_number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""
        for line_number, raw in enumerate(text.splitlines(), start=1):
            clean = raw.strip()
            if clean:
                lines.append((f"page:{page_number}:line:{line_number}", clean, f"{page_number}:{line_number}"))
    return _index_from_lines(lines, filename=filename, source_type="pdf")


def parse_text(data: bytes, filename: str = "") -> ContractIndex:
    text = data.decode("utf-8", errors="replace")
    lines: list[tuple[str, str, str]] = []
    for line_number, raw in enumerate(text.splitlines(), start=1):
        clean = raw.strip()
        if clean:
            lines.append((str(line_number), clean, str(line_number)))
    return _index_from_lines(lines, filename=filename, source_type="text")


def parse_contract(filename: str, data: bytes) -> ContractIndex:
    """按扩展名选择确定性解析器并补齐元信息。"""
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".docx":
        index = parse_docx(data, filename)
    elif suffix == ".pdf":
        index = parse_pdf(data, filename)
    else:
        index = parse_text(data, filename)
    index.sha256 = hashlib.sha256(data).hexdigest()
    index.total_chars = sum(len(p.text) for p in index.paragraphs)
    if not index.contract_title and index.paragraphs:
        index.contract_title = index.paragraphs[0].text[:120]
    return index


def iter_docx_paragraph_items(doc: Any) -> list[tuple[str, Any]]:
    """按与 parse_docx 完全一致的顺序遍历 docx 段落，返回 (paragraph_id, Paragraph)。

    用于批注回写：必须对同一个 Document 对象调用，拿到的 Paragraph 才能挂载批注。
    """
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    result: list[tuple[str, Any]] = []
    counter = 0
    for kind, element in _iter_docx_blocks(doc.element.body):
        if kind == "p":
            para = Paragraph(element, doc)
            if not (para.text or "").strip():
                continue
            counter += 1
            result.append((f"P-{counter:03d}", para))
        else:
            table = Table(element, doc)
            for _, _, cell in _iter_table_cells(table):
                for para in cell.paragraphs:
                    if not (para.text or "").strip():
                        continue
                    counter += 1
                    result.append((f"P-{counter:03d}", para))
    return result


def docx_body_paragraphs(data: bytes) -> list[tuple[str, Any]]:
    """从 docx 字节流重建段落映射（仅用于校验编号一致性）。"""
    from docx import Document

    doc = Document(io.BytesIO(data))
    return iter_docx_paragraph_items(doc)
