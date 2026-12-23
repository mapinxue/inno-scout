from __future__ import annotations

from typing import Any

from pydantic_ai import Agent, RunContext


def register_knowledge_tools(agent: Agent[Any, Any]) -> None:
    """在 PydanticAI Agent 上注册 3 个按需知识读取工具（严格限定在已挂载文件范围内）。

    要求 `ctx.deps` 暴露 `knowledge_store` 与 `knowledge_mounts` 两个属性。
    """

    @agent.tool
    def list_mounted_knowledge(ctx: RunContext[Any]) -> list[dict[str, Any]]:
        """列出项目已挂载的知识文档清单（路径、标题、20-80 字简介、是否已有 AI 分析）。"""
        store = getattr(ctx.deps, "knowledge_store", None)
        mounts = getattr(ctx.deps, "knowledge_mounts", None) or []
        if store is None or not mounts:
            return []
        try:
            summary = store.resolve_mounts(mounts)
        except Exception:  # noqa: BLE001 - 工具错误以空结果回传，不中断推理
            return []
        return [
            {
                "path": ref.path,
                "title": ref.title,
                "description": ref.description,
                "has_ai_analysis": ref.has_ai_analysis,
            }
            for ref in summary.references
        ]

    @agent.tool
    def search_mounted_knowledge(ctx: RunContext[Any], query: str) -> list[dict[str, Any]]:
        """在已挂载知识文档的 AI 分析与原文中按关键词检索，返回匹配片段与文档路径。"""
        store = getattr(ctx.deps, "knowledge_store", None)
        mounts = getattr(ctx.deps, "knowledge_mounts", None) or []
        if store is None or not mounts:
            return []
        try:
            return store.search_mounted_files(mounts, query)
        except Exception:  # noqa: BLE001
            return []

    @agent.tool
    def read_knowledge_file(
        ctx: RunContext[Any],
        path: str,
        part: str = "analysis",
    ) -> dict[str, Any]:
        """读取单个已挂载知识文档。path 为挂载清单中的路径；part 可选 analysis（AI 提炼）/ original（原始 Markdown）/ both。"""
        store = getattr(ctx.deps, "knowledge_store", None)
        mounts = getattr(ctx.deps, "knowledge_mounts", None) or []
        if store is None or not mounts:
            return {"error": "当前项目没有挂载知识文档"}
        try:
            return store.read_mounted_file(mounts, path, part=part or "analysis")
        except Exception as exc:  # noqa: BLE001 - 未挂载/不存在等情况原样回传给模型
            return {"error": str(exc), "path": path}
