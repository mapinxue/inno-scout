from __future__ import annotations

import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic_ai import RunContext

from inno_scout.plugins.executor import execute_plugin
from inno_scout.plugins.models import PluginRecord, PluginRuntime
from inno_scout.plugins.store import PluginStore

_DESCRIPTION_MAX_CHARS = 80


def resolve_mounted_plugins(
    plugin_store: PluginStore,
    plugin_ids: list[int],
) -> list[PluginRecord]:
    """按 ID 顺序加载已挂载插件：跳过不存在或已禁用的插件，并按顺序去重。"""
    plugins: list[PluginRecord] = []
    seen: set[int] = set()
    for raw_id in plugin_ids or []:
        try:
            plugin_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if plugin_id in seen:
            continue
        seen.add(plugin_id)
        plugin = plugin_store.get_plugin(plugin_id)
        if plugin is None or not plugin.enabled:
            continue
        plugins.append(plugin)
    return plugins


def _short_description(description: str) -> str:
    clean = " ".join((description or "").split())
    if len(clean) <= _DESCRIPTION_MAX_CHARS:
        return clean
    return clean[: _DESCRIPTION_MAX_CHARS - 1].rstrip() + "…"


def build_plugin_skill_manifest(plugins: list[PluginRecord]) -> str:
    """构建轻量插件技能参考清单（仅 slug/名称/运行时/简介/环境变量名，绝不含源码与密钥值）。"""
    if not plugins:
        return ""
    lines = [
        "## 已挂载插件技能参考清单",
        "",
        "以下仅列出轻量元数据（未展开 Skill 文档与脚本源码）。",
        "请先按简介判断相关性，再按需读取对应 `plugin.md`（`SKILL.md`）并通过挂载插件工具执行：",
        "- 工具：`list_mounted_plugins` / `read_plugin_skill` / `run_mounted_plugin`",
        "- CLI 工作区：`skills/INDEX.md`、`skills/<slug>/SKILL.md`、`skills/<slug>/run.py`（或 `run.sh`）",
        "- 只能访问清单中已挂载的插件；未挂载的 slug 会被拒绝。",
        "",
    ]
    for plugin in plugins:
        env_keys = [s.key_name for s in plugin.secrets]
        env_label = ", ".join(f"`{k}`" for k in env_keys) if env_keys else "（无）"
        desc = _short_description(plugin.description)
        lines.append(
            f"- `{plugin.slug}` — {plugin.name}（runtime={plugin.runtime.value}）：{desc}；"
            f"环境变量名：{env_label}"
        )
    return "\n".join(lines).strip()


def _call_provider(provider: Any, ctx: RunContext[Any]) -> Any:
    """兼容 provider 为值、零参可调用对象、单参(ctx) 可调用对象三种写法。"""
    if not callable(provider):
        return provider
    try:
        sig = inspect.signature(provider)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(
            p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values()
        )
    except (TypeError, ValueError):
        return provider(ctx)
    if positional or has_varargs:
        return provider(ctx)
    return provider()


def _resolve_plugins(
    ctx: RunContext[Any],
    get_store: Any,
    get_mounts: Any,
) -> tuple[PluginStore | None, list[PluginRecord]]:
    store = _call_provider(get_store, ctx)
    if store is None:
        return None, []
    mounts_raw = _call_provider(get_mounts, ctx) or []
    try:
        mounts = [int(m) for m in mounts_raw]
    except (TypeError, ValueError):
        mounts = []
    return store, resolve_mounted_plugins(store, mounts)


def register_plugin_skill_tools(
    agent: Any,
    *,
    get_store: Callable[..., PluginStore | None] | PluginStore | None,
    get_mounts: Callable[..., list[int]] | list[int] | None,
) -> None:
    """在 PydanticAI Agent 上注册 3 个按需插件 Skill 工具（严格限定在已挂载且启用的插件内）。"""

    @agent.tool
    def list_mounted_plugins(ctx: RunContext[Any]) -> list[dict[str, Any]]:
        """列出项目已挂载且启用的插件技能（slug、名称、简介、运行时、超时、环境变量名）。"""
        _, plugins = _resolve_plugins(ctx, get_store, get_mounts)
        return [
            {
                "slug": p.slug,
                "name": p.name,
                "description": _short_description(p.description),
                "runtime": p.runtime.value,
                "timeout_seconds": p.timeout_seconds,
                "env_keys": [s.key_name for s in p.secrets],
            }
            for p in plugins
        ]

    @agent.tool
    def read_plugin_skill(ctx: RunContext[Any], slug: str) -> str:
        """读取已挂载插件的 plugin.md（SKILL.md）技能说明与输入输出契约。"""
        _, plugins = _resolve_plugins(ctx, get_store, get_mounts)
        clean_slug = (slug or "").strip()
        plugin = next((p for p in plugins if p.slug == clean_slug), None)
        if plugin is None:
            return f"错误：插件 `{clean_slug}` 未挂载或已禁用，拒绝访问。"
        return plugin.plugin_md

    @agent.tool
    async def run_mounted_plugin(
        ctx: RunContext[Any],
        slug: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行一个已挂载插件：传入 JSON payload，返回运行结果（stdout/parsed_json 等）。"""
        store, plugins = _resolve_plugins(ctx, get_store, get_mounts)
        clean_slug = (slug or "").strip()
        plugin = next((p for p in plugins if p.slug == clean_slug), None)
        if store is None or plugin is None:
            message = f"错误：插件 `{clean_slug}` 未挂载或已禁用，拒绝执行。"
            return {
                "ok": False,
                "exit_code": -1,
                "duration_ms": 0.0,
                "parsed_json": None,
                "stdout": "",
                "stderr": message,
                "error": message,
            }
        secrets_map = store.get_decrypted_secrets(plugin.id)
        result = await execute_plugin(
            plugin,
            secrets_map=secrets_map,
            input_payload=payload or {},
        )
        try:
            store.record_run(plugin.id, ok=result.ok)
        except Exception:  # noqa: BLE001 - 记录运行状态失败不影响返回结果
            pass
        return {
            "ok": result.ok,
            "exit_code": result.exit_code,
            "duration_ms": result.duration_ms,
            "parsed_json": result.parsed_json,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }


_PYTHON_RUN_HELPER = """#!/usr/bin/env python3
\"\"\"运行此插件技能：从 stdin 读取 JSON payload 并调用 script.py。\"\"\"
import json
import os
import subprocess
import sys

raw = sys.stdin.read().strip() or "{}"
try:
    json.loads(raw)
except json.JSONDecodeError as exc:
    sys.stderr.write(f"Invalid JSON payload on stdin: {exc}\\n")
    sys.exit(2)

env = dict(os.environ)
env["PLUGIN_INPUT_JSON"] = raw
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "script.py")
sys.exit(subprocess.call([sys.executable, script], env=env))
"""

_TS_RUN_HELPER = """#!/usr/bin/env sh
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
PLUGIN_INPUT_JSON="$(cat)"
export PLUGIN_INPUT_JSON
exec node --experimental-strip-types --no-warnings "$DIR/script.ts"
"""


def materialize_mounted_skills(
    plugin_store: PluginStore,
    plugin_ids: list[int],
    dest_dir: Path,
) -> Path:
    """把已挂载插件技能物化为标准 skills/ 目录，供 codex / claude_code CLI 引擎按需读取与执行。

    - skills/INDEX.md：轻量清单（不含源码与密钥值）
    - skills/<slug>/SKILL.md：插件 plugin.md
    - skills/<slug>/script.py | script.ts：插件脚本源码
    - skills/<slug>/run.py | run.sh：从 stdin 读取 JSON payload 的调用辅助脚本
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    plugins = resolve_mounted_plugins(plugin_store, plugin_ids)
    manifest = build_plugin_skill_manifest(plugins)
    index_text = manifest or (
        "# 已挂载插件技能索引\n\n当前项目未挂载任何已启用的插件技能。"
    )
    (dest / "INDEX.md").write_text(index_text + "\n", encoding="utf-8")

    for plugin in plugins:
        skill_dir = dest / plugin.slug
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(plugin.plugin_md or "", encoding="utf-8")
        if plugin.runtime == PluginRuntime.TYPESCRIPT:
            (skill_dir / "script.ts").write_text(plugin.script_code or "", encoding="utf-8")
            run_path = skill_dir / "run.sh"
            run_path.write_text(_TS_RUN_HELPER, encoding="utf-8")
            run_path.chmod(0o755)
        else:
            (skill_dir / "script.py").write_text(plugin.script_code or "", encoding="utf-8")
            run_path = skill_dir / "run.py"
            run_path.write_text(_PYTHON_RUN_HELPER, encoding="utf-8")
            run_path.chmod(0o755)

    return dest
