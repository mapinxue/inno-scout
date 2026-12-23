from __future__ import annotations

import os
import re
import shutil
import tempfile
from contextlib import suppress
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from inno_scout.knowledge.models import (
    KnowledgeMountSummary,
    KnowledgeNode,
    KnowledgeNote,
)

_VALID_AI_STATUSES: set[str] = {"idle", "pending", "running", "ready", "failed"}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()

_FRONTMATTER_RE = re.compile(
    r"^\ufeff?---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)",
    re.DOTALL,
)


def split_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    """拆分可选 YAML frontmatter 与正文；无 frontmatter 或解析失败时安全降级。"""
    text = content or ""
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return {}, text
    raw_yaml = match.group(1)
    body = text[match.end() :]
    try:
        parsed = yaml.safe_load(raw_yaml)
    except yaml.YAMLError:
        parsed = None
    meta = parsed if isinstance(parsed, dict) else {}
    return meta, body


def render_frontmatter(meta: dict[str, Any], body: str) -> str:
    """把元数据渲染为 YAML frontmatter + 正文。"""
    yaml_text = yaml.safe_dump(
        meta,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()
    clean_body = (body or "").strip()
    if clean_body:
        return f"---\n{yaml_text}\n---\n\n{clean_body}\n"
    return f"---\n{yaml_text}\n---\n"


def _normalize_tags(value: Any) -> list[str]:
    if isinstance(value, list | tuple):
        tags = [str(item).strip() for item in value if str(item).strip()]
    elif isinstance(value, str):
        tags = [t.strip() for t in re.split(r"[,，\s]+", value) if t.strip()]
    else:
        tags = []
    seen: set[str] = set()
    result: list[str] = []
    for tag in tags:
        if tag not in seen:
            seen.add(tag)
            result.append(tag)
    return result


def _normalize_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


def normalize_metadata(meta: dict[str, Any], *, fallback_title: str = "") -> dict[str, Any]:
    """把 frontmatter 元数据规整为标准字段。"""
    title = str(meta.get("title") or "").strip() or fallback_title
    raw_updated = meta.get("updated_at")
    if isinstance(raw_updated, datetime | date):
        updated_at = raw_updated.isoformat()
    else:
        updated_at = str(raw_updated or "").strip()
    return {
        "title": title,
        "summary": str(meta.get("summary") or "").strip(),
        "tags": _normalize_tags(meta.get("tags")),
        "source_filename": str(meta.get("source_filename") or "").strip(),
        "ai_extracted": _normalize_bool(meta.get("ai_extracted", False)),
        "updated_at": updated_at,
    }


def _normalize_rel_path(rel_path: str) -> str:
    """严格规范化相对路径并拒绝任何越界/隐藏路径。"""
    if not isinstance(rel_path, str):
        raise ValueError("路径必须是字符串")
    raw = rel_path.strip()
    if not raw:
        raise ValueError("路径不能为空")
    if "\x00" in raw:
        raise ValueError("路径包含非法空字节")
    if "\\" in raw:
        raise ValueError("路径不允许包含反斜杠")
    if raw.startswith("/"):
        raise ValueError("路径必须是相对于知识库根目录的相对路径")

    parts = [part for part in raw.split("/") if part != ""]
    if not parts:
        raise ValueError("路径不能为空")
    for part in parts:
        if part in (".", ".."):
            raise ValueError("路径不允许包含 .. 或 . 片段")
        if part.startswith("."):
            raise ValueError("路径不允许包含隐藏文件或隐藏目录")
        if part != part.strip():
            raise ValueError("路径片段不能包含首尾空白")
    return "/".join(parts)


def _normalize_note_path(rel_path: str) -> str:
    normalized = _normalize_rel_path(rel_path)
    if not normalized.lower().endswith(".md"):
        normalized = f"{normalized}.md"
    return normalized


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-knowledge-", suffix=".md")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    except Exception:
        with suppress(OSError):
            tmp_path.unlink()
        raise


def _mtime_iso(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()
    except OSError:
        return ""


class KnowledgeStore:
    """基于文件系统的 Markdown 知识库（纯文件夹 + .md 笔记）。"""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.root_dir = self.root_dir.resolve()

    # --- path guards ---

    def _resolve_fs(self, rel_path: str) -> Path:
        target = (self.root_dir / rel_path).resolve()
        if target != self.root_dir and self.root_dir not in target.parents:
            raise ValueError("路径越界，拒绝访问")
        return target

    # --- tree / folders ---

    def _file_node(self, path: Path, rel: str) -> KnowledgeNode:
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            content = ""
        meta, _body = split_frontmatter(content)
        stem = path.stem
        normalized = normalize_metadata(meta, fallback_title=stem)
        try:
            size_bytes = path.stat().st_size
        except OSError:
            size_bytes = len(content.encode("utf-8"))
        ai = self.get_ai_analysis(rel)
        status = ai["ai_status"]
        return KnowledgeNode(
            name=path.name,
            path=rel,
            kind="file",
            title=normalized["title"],
            summary=normalized["summary"],
            tags=normalized["tags"],
            source_filename=normalized["source_filename"],
            ai_extracted=normalized["ai_extracted"],
            ai_status=status if status in _VALID_AI_STATUSES else "idle",
            has_ai_analysis=bool(ai["ai_analysis"].strip()),
            size_bytes=size_bytes,
            updated_at=normalized["updated_at"] or _mtime_iso(path),
        )

    def _folder_node(self, folder: Path, rel: str) -> KnowledgeNode:
        return KnowledgeNode(
            name=folder.name,
            path=rel,
            kind="folder",
            title=folder.name,
            updated_at=_mtime_iso(folder),
            children=self._list_children(folder, rel),
        )

    def list_tree(self) -> list[KnowledgeNode]:
        """列出整棵目录树：文件夹在前、.md 文件在后，按字母排序；空文件夹也保留。"""
        return self._list_children(self.root_dir, "")

    def _list_children(self, folder: Path, rel: str) -> list[KnowledgeNode]:
        try:
            entries = sorted(folder.iterdir(), key=lambda p: (p.name.lower(), p.name))
        except OSError:
            return []
        dirs = [
            e for e in entries if e.is_dir() and not e.name.startswith(".") and not e.is_symlink()
        ]
        files = [
            e
            for e in entries
            if e.is_file() and e.suffix.lower() == ".md" and not e.name.startswith(".")
        ]
        nodes: list[KnowledgeNode] = []
        for directory in dirs:
            child_rel = f"{rel}/{directory.name}" if rel else directory.name
            nodes.append(self._folder_node(directory, child_rel))
        for file_path in files:
            child_rel = f"{rel}/{file_path.name}" if rel else file_path.name
            nodes.append(self._file_node(file_path, child_rel))
        return nodes

    def create_folder(self, rel_path: str) -> KnowledgeNode:
        normalized = _normalize_rel_path(rel_path)
        target = self._resolve_fs(normalized)
        if target.exists() and not target.is_dir():
            raise ValueError(f"路径已存在同名文件: {normalized}")
        target.mkdir(parents=True, exist_ok=True)
        return self._folder_node(target, normalized)

    def rename_folder(self, old_path: str, new_path: str) -> KnowledgeNode:
        old_rel = _normalize_rel_path(old_path)
        new_rel = _normalize_rel_path(new_path)
        old_target = self._resolve_fs(old_rel)
        new_target = self._resolve_fs(new_rel)
        if not old_target.exists():
            raise FileNotFoundError(f"文件夹不存在: {old_rel}")
        if not old_target.is_dir():
            raise ValueError(f"路径不是文件夹: {old_rel}")
        if old_rel == new_rel:
            return self._folder_node(old_target, old_rel)
        if new_target.exists():
            raise ValueError(f"目标路径已存在: {new_rel}")
        new_target.parent.mkdir(parents=True, exist_ok=True)
        old_target.rename(new_target)
        self._move_sidecar(old_rel, new_rel)
        self._sync_sidecar_sources(new_rel)
        return self._folder_node(new_target, new_rel)

    def delete_folder(self, rel_path: str, recursive: bool = False) -> None:
        normalized = _normalize_rel_path(rel_path)
        target = self._resolve_fs(normalized)
        if not target.exists():
            raise FileNotFoundError(f"文件夹不存在: {normalized}")
        if not target.is_dir():
            raise ValueError(f"路径不是文件夹: {normalized}")
        if any(target.iterdir()):
            if not recursive:
                raise ValueError("文件夹非空；如需删除请设置 recursive=true")
            shutil.rmtree(target)
        else:
            target.rmdir()
        self._delete_sidecar_tree(normalized)

    # --- ai analysis sidecars (.ai/<note_rel_path>) ---

    def _sidecar_path(self, rel_path: str) -> Path:
        return self._resolve_fs(f".ai/{rel_path}")

    def _read_sidecar(self, rel_path: str) -> tuple[Path, dict[str, Any], str]:
        normalized = _normalize_note_path(rel_path)
        sidecar = self._sidecar_path(normalized)
        if not sidecar.is_file():
            return sidecar, {}, ""
        try:
            raw = sidecar.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return sidecar, {}, ""
        meta, body = split_frontmatter(raw)
        return sidecar, meta, body

    def _write_sidecar(
        self,
        rel_path: str,
        *,
        status: str,
        analysis: str,
        updated_at: str = "",
        error: str = "",
        ai_engine: str = "",
    ) -> Path:
        normalized = _normalize_note_path(rel_path)
        if status not in _VALID_AI_STATUSES:
            raise ValueError(f"非法的 AI 分析状态: {status}")
        sidecar = self._sidecar_path(normalized)
        meta = {
            "source_note": normalized,
            "ai_status": status,
            "ai_engine": ai_engine.strip(),
            "ai_updated_at": updated_at,
            "ai_error": error,
        }
        _atomic_write(sidecar, render_frontmatter(meta, analysis))
        return sidecar

    def get_ai_analysis(self, rel_path: str) -> dict[str, Any]:
        """读取笔记关联的 AI 分析 sidecar（`.ai/<rel_path>`）。"""
        normalized = _normalize_note_path(rel_path)
        sidecar, meta, body = self._read_sidecar(normalized)
        if not sidecar.is_file():
            return {
                "ai_status": "idle",
                "ai_analysis": "",
                "ai_updated_at": "",
                "ai_error": "",
                "ai_engine": "",
                "ai_path": "",
            }
        raw_status = str(meta.get("ai_status") or "").strip()
        analysis = body.strip()
        if raw_status not in _VALID_AI_STATUSES:
            raw_status = "ready" if analysis else "idle"
        raw_updated = meta.get("ai_updated_at")
        if isinstance(raw_updated, datetime | date):
            updated_at = raw_updated.isoformat()
        else:
            updated_at = str(raw_updated or "").strip()
        return {
            "ai_status": raw_status,
            "ai_analysis": analysis,
            "ai_updated_at": updated_at,
            "ai_error": str(meta.get("ai_error") or "").strip(),
            "ai_engine": str(meta.get("ai_engine") or "").strip(),
            "ai_path": f".ai/{normalized}",
        }

    def set_ai_status(self, rel_path: str, status: str, *, error: str = "") -> None:
        """更新 AI 分析状态（保留已有分析正文与引擎记录）。"""
        if status not in _VALID_AI_STATUSES:
            raise ValueError(f"非法的 AI 分析状态: {status}")
        normalized = _normalize_note_path(rel_path)
        _sidecar, meta, body = self._read_sidecar(normalized)
        previous_updated = meta.get("ai_updated_at")
        if isinstance(previous_updated, datetime | date):
            updated_at = previous_updated.isoformat()
        else:
            updated_at = str(previous_updated or "").strip()
        if status in {"pending", "running"} and not updated_at:
            updated_at = _now_iso()
        self._write_sidecar(
            normalized,
            status=status,
            analysis=body,
            updated_at=updated_at,
            error=error,
            ai_engine=str(meta.get("ai_engine") or "").strip(),
        )

    def save_ai_analysis(
        self,
        rel_path: str,
        analysis_md: str,
        *,
        status: str = "ready",
        error: str = "",
        ai_engine: str = "",
    ) -> KnowledgeNote:
        """写入/更新笔记的 AI 分析 sidecar 并返回最新笔记。"""
        normalized = _normalize_note_path(rel_path)
        target = self._resolve_fs(normalized)
        if not target.is_file():
            raise FileNotFoundError(f"笔记不存在: {normalized}")
        _sidecar, existing_meta, _body = self._read_sidecar(normalized)
        effective_engine = ai_engine.strip() or str(existing_meta.get("ai_engine") or "").strip()
        self._write_sidecar(
            normalized,
            status=status,
            analysis=(analysis_md or "").strip(),
            updated_at=_now_iso(),
            error=error,
            ai_engine=effective_engine,
        )
        return self.get_note(normalized)

    def _move_sidecar(self, old_rel: str, new_rel: str) -> None:
        old_ai = self._sidecar_path(old_rel)
        new_ai = self._sidecar_path(new_rel)
        if old_ai == new_ai or not old_ai.exists():
            return
        new_ai.parent.mkdir(parents=True, exist_ok=True)
        if new_ai.is_dir():
            shutil.rmtree(new_ai)
        elif new_ai.exists():
            new_ai.unlink()
        old_ai.replace(new_ai)
        if new_ai.is_file():
            self._rewrite_sidecar_source(new_ai)
        elif new_ai.is_dir():
            self._sync_sidecar_sources(new_rel)

    def _rewrite_sidecar_source(self, sidecar: Path) -> None:
        try:
            rel = sidecar.relative_to(self.root_dir / ".ai").as_posix()
        except ValueError:
            return
        try:
            raw = sidecar.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        meta, body = split_frontmatter(raw)
        meta["source_note"] = rel
        _atomic_write(sidecar, render_frontmatter(meta, body))

    def _sync_sidecar_sources(self, ai_rel_dir: str) -> None:
        ai_root = self._resolve_fs(f".ai/{ai_rel_dir}")
        if not ai_root.exists():
            return
        if ai_root.is_file():
            self._rewrite_sidecar_source(ai_root)
            return
        for sidecar in ai_root.rglob("*.md"):
            if sidecar.is_file():
                self._rewrite_sidecar_source(sidecar)

    def _delete_sidecar(self, rel_path: str) -> None:
        sidecar = self._sidecar_path(_normalize_note_path(rel_path))
        with suppress(FileNotFoundError, OSError):
            if sidecar.is_file():
                sidecar.unlink()
        self._prune_ai_dirs(sidecar.parent)

    def _delete_sidecar_tree(self, rel_path: str) -> None:
        normalized = _normalize_rel_path(rel_path)
        sidecar_dir = self._sidecar_path(normalized)
        if sidecar_dir.is_dir():
            shutil.rmtree(sidecar_dir, ignore_errors=True)
        elif sidecar_dir.is_file():
            with suppress(OSError):
                sidecar_dir.unlink()
        self._prune_ai_dirs(sidecar_dir.parent)

    def _prune_ai_dirs(self, directory: Path) -> None:
        ai_root = self.root_dir / ".ai"
        current = directory
        while current != ai_root and ai_root in current.parents:
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent

    # --- notes ---

    def _build_note(self, path: Path, rel: str) -> KnowledgeNote:
        content = path.read_text(encoding="utf-8", errors="replace")
        meta, body = split_frontmatter(content)
        normalized = normalize_metadata(meta, fallback_title=path.stem)
        ai = self.get_ai_analysis(rel)
        try:
            size_bytes = path.stat().st_size
        except OSError:
            size_bytes = len(content.encode("utf-8"))
        parent = path.parent.relative_to(self.root_dir).as_posix()
        folder = "" if parent == "." else parent
        return KnowledgeNote(
            path=rel,
            folder=folder,
            name=path.name,
            title=normalized["title"],
            summary=normalized["summary"],
            tags=normalized["tags"],
            source_filename=normalized["source_filename"],
            ai_extracted=normalized["ai_extracted"],
            content=content,
            body=body,
            updated_at=normalized["updated_at"] or _mtime_iso(path),
            size_bytes=size_bytes,
            ai_status=ai["ai_status"],
            ai_analysis=ai["ai_analysis"],
            ai_updated_at=ai["ai_updated_at"],
            ai_error=ai["ai_error"],
            ai_engine=ai["ai_engine"],
            ai_path=ai["ai_path"],
        )

    def get_note(self, rel_path: str) -> KnowledgeNote:
        normalized = _normalize_note_path(rel_path)
        target = self._resolve_fs(normalized)
        if not target.exists():
            raise FileNotFoundError(f"笔记不存在: {normalized}")
        if target.is_dir():
            raise ValueError(f"路径是文件夹而非笔记: {normalized}")
        return self._build_note(target, normalized)

    def save_note(
        self,
        rel_path: str,
        content: str,
        new_path: str | None = None,
    ) -> KnowledgeNote:
        normalized = _normalize_note_path(rel_path)
        target = self._resolve_fs(normalized)
        if target.exists() and target.is_dir():
            raise ValueError(f"路径是文件夹而非笔记: {normalized}")

        if new_path:
            new_rel = _normalize_note_path(new_path)
            new_target = self._resolve_fs(new_rel)
            if new_target.exists() and new_target.is_dir():
                raise ValueError(f"目标路径是文件夹: {new_rel}")
            if new_rel != normalized:
                new_target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target.replace(new_target)
                _atomic_write(new_target, content)
                self._move_sidecar(normalized, new_rel)
                return self._build_note(new_target, new_rel)

        _atomic_write(target, content)
        return self._build_note(target, normalized)

    def delete_note(self, rel_path: str) -> None:
        normalized = _normalize_note_path(rel_path)
        target = self._resolve_fs(normalized)
        if not target.exists():
            raise FileNotFoundError(f"笔记不存在: {normalized}")
        if target.is_dir():
            raise ValueError(f"路径是文件夹而非笔记: {normalized}")
        target.unlink()
        self._delete_sidecar(normalized)

    def move_note(
        self,
        old_path: str,
        target_folder: str = "",
        new_name: str = "",
    ) -> KnowledgeNote:
        """移动/重命名笔记，并同步移动其关联的 `.ai/<path>` 分析 sidecar。"""
        old_rel = _normalize_note_path(old_path)
        old_target = self._resolve_fs(old_rel)
        if not old_target.exists():
            raise FileNotFoundError(f"笔记不存在: {old_rel}")
        if old_target.is_dir():
            raise ValueError(f"路径是文件夹而非笔记: {old_rel}")

        folder = _normalize_rel_path(target_folder) if (target_folder or "").strip() else ""
        raw_name = (new_name or "").strip()
        if raw_name:
            if "/" in raw_name or "\\" in raw_name or raw_name in {".", ".."}:
                raise ValueError("新文件名不能包含路径分隔符")
            name = raw_name if raw_name.lower().endswith(".md") else f"{raw_name}.md"
            if name.startswith("."):
                raise ValueError("文件名不能以 . 开头")
        else:
            name = old_target.name
        new_rel = _normalize_note_path(f"{folder}/{name}" if folder else name)
        if new_rel == old_rel:
            return self.get_note(old_rel)

        new_target = self._resolve_fs(new_rel)
        if new_target.exists():
            if new_target.is_dir():
                raise ValueError(f"目标路径是文件夹: {new_rel}")
            raise FileExistsError(f"目标路径已存在: {new_rel}")
        new_target.parent.mkdir(parents=True, exist_ok=True)
        old_target.rename(new_target)
        self._move_sidecar(old_rel, new_rel)
        return self.get_note(new_rel)

    # --- mounts ---

    def _collect_mount_files(self, mount: str) -> tuple[str, list[str]]:
        try:
            rel = _normalize_rel_path(mount)
        except ValueError:
            return "", []
        target = self._resolve_fs(rel)
        if target.is_dir():
            files: list[str] = []
            for md in sorted(
                target.rglob("*.md"),
                key=lambda p: p.relative_to(self.root_dir).as_posix().lower(),
            ):
                rel_path = md.relative_to(self.root_dir).as_posix()
                if not md.is_file():
                    continue
                if any(seg.startswith(".") for seg in rel_path.split("/")):
                    continue
                files.append(rel_path)
            return rel, files
        if target.is_file() and target.suffix.lower() == ".md":
            return rel, [rel]
        if not target.exists():
            candidate = f"{rel}.md"
            candidate_target = self._resolve_fs(candidate)
            if candidate_target.is_file():
                return candidate, [candidate]
        return rel, []

    def resolve_mounts(
        self,
        mounts: list[str],
        max_chars: int = 24000,
    ) -> KnowledgeMountSummary:
        """解析项目 / 合同审查挂载：支持文件夹（递归）与单个 .md 文件，缺失路径优雅跳过。"""
        resolved_mounts: list[str] = []
        seen_mounts: set[str] = set()
        files: list[str] = []
        seen_files: set[str] = set()

        for mount in mounts or []:
            if not isinstance(mount, str) or not mount.strip():
                continue
            normalized_mount, collected = self._collect_mount_files(mount)
            if not normalized_mount:
                continue
            if not collected:
                continue
            if normalized_mount not in seen_mounts:
                seen_mounts.add(normalized_mount)
                resolved_mounts.append(normalized_mount)
            for rel in collected:
                if rel not in seen_files:
                    seen_files.add(rel)
                    files.append(rel)

        limit = max(0, int(max_chars))
        blocks: list[str] = []
        included: list[str] = []
        total_chars = 0

        for rel in files:
            try:
                note = self.get_note(rel)
            except (OSError, ValueError):
                continue
            if note.ai_analysis.strip():
                ai_path = note.ai_path or f".ai/{rel}"
                body_text = note.body.strip() or note.content.strip()
                block = (
                    f"### [Knowledge: {rel}]\n"
                    f"#### AI 提炼要点与分析 (linked: {ai_path})\n"
                    f"{note.ai_analysis.strip()}\n\n"
                    f"#### 原文件提取全文\n"
                    f"{body_text}"
                )
            else:
                block = f"### [Knowledge: {rel}]\n{note.content.strip()}"
            separator = "\n\n" if blocks else ""
            remaining = limit - total_chars - len(separator)
            if remaining <= 0:
                break
            if len(block) > remaining:
                header = f"### [Knowledge: {rel}]\n"
                if remaining <= len(header):
                    break
                block = block[:remaining]
                blocks.append(block)
                included.append(rel)
                total_chars += len(separator) + len(block)
                break
            blocks.append(block)
            included.append(rel)
            total_chars += len(separator) + len(block)

        context_markdown = "\n\n".join(blocks)
        return KnowledgeMountSummary(
            mounts=resolved_mounts,
            file_count=len(included),
            total_chars=len(context_markdown),
            files=included,
            context_markdown=context_markdown,
        )
