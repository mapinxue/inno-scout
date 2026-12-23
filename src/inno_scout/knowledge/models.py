from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AIStatus = Literal["idle", "pending", "running", "ready", "failed"]


class KnowledgeNode(BaseModel):
    """知识库目录树节点：纯文件夹 + Markdown 笔记（无“知识库”实体）。"""

    name: str
    path: str  # 相对于 vault 根目录的 POSIX 路径
    kind: Literal["folder", "file"]
    title: str = ""
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    source_filename: str = ""
    ai_extracted: bool = False
    ai_status: AIStatus = "idle"
    has_ai_analysis: bool = False
    size_bytes: int = 0
    updated_at: str = ""
    children: list[KnowledgeNode] = Field(default_factory=list)


class KnowledgeNote(BaseModel):
    """单篇 Markdown 知识笔记。"""

    path: str
    folder: str
    name: str
    title: str
    summary: str
    tags: list[str]
    source_filename: str
    ai_extracted: bool
    content: str  # 完整 Markdown（含可选 YAML frontmatter）
    body: str  # 去掉 frontmatter 后的 Markdown 正文
    updated_at: str
    size_bytes: int
    ai_status: AIStatus = "idle"
    ai_analysis: str = ""
    ai_updated_at: str = ""
    ai_error: str = ""
    ai_engine: str = ""  # 生成该分析的引擎：codex / claude_code / builtin / deterministic
    ai_path: str = ""  # 相对路径，如 .ai/ops/prod.md（存在分析时）


class KnowledgeReference(BaseModel):
    """挂载索引中的单篇知识文档引用（轻量：仅路径 / 标题 / 20-80 字简介）。"""

    path: str
    title: str
    description: str
    has_ai_analysis: bool = False
    ai_path: str = ""
    size_bytes: int = 0


class KnowledgeMountSummary(BaseModel):
    """挂载到项目 / 合同审查的解析结果（轻量参考清单，不展开全文）。"""

    mounts: list[str] = Field(default_factory=list)
    file_count: int = 0
    total_chars: int = 0
    files: list[str] = Field(default_factory=list)
    context_markdown: str = ""
    references: list[KnowledgeReference] = Field(default_factory=list)
