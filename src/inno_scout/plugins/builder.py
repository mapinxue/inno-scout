from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from inno_scout.config import AppSettings
from inno_scout.engines import ClaudeCodeEngine, CodexEngine, create_cli_engine

if TYPE_CHECKING:
    from inno_scout.ai import ModelConfig

CHAT_ENGINE_ORDER: tuple[str, ...] = ("codex", "claude_code", "builtin")

_ENGINE_LABELS: dict[str, str] = {
    "codex": "Codex CLI",
    "claude_code": "Claude Code CLI",
    "builtin": "内置 LLM (PydanticAI)",
}


class PluginChatEngineInfo(BaseModel):
    kind: Literal["codex", "claude_code", "builtin"]
    label: str
    configured: bool
    available: bool
    model: str = ""
    detail: str = ""


class PluginChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class PluginEnvHint(BaseModel):
    key_name: str
    is_secret: bool = True
    description: str = ""


class PluginDraft(BaseModel):
    slug: str
    name: str
    description: str
    runtime: Literal["python", "typescript"] = "python"
    plugin_md: str
    script_code: str
    timeout_seconds: int = 30
    env_hints: list[PluginEnvHint] = Field(default_factory=list)


class PluginChatRequest(BaseModel):
    engine: str = ""
    messages: list[PluginChatMessage]
    current_draft: PluginDraft | None = None


class PluginChatResponse(BaseModel):
    reply: str
    engine_used: str
    draft: PluginDraft | None = None


class _ChatPayload(BaseModel):
    """LLM 结构化输出契约：自然语言回复 + 可选的插件草稿。"""

    reply: str
    draft: PluginDraft | None = None


def list_configured_chat_engines(
    settings: AppSettings,
    model_config: ModelConfig,
    *,
    mock_ai: bool = False,
) -> list[PluginChatEngineInfo]:
    """按 codex -> claude_code -> builtin 顺序返回各对话引擎的配置与可用状态。"""
    engines: list[PluginChatEngineInfo] = []

    # 1) codex
    codex_configured = bool(
        model_config.openai_api_key or os.environ.get("OPENAI_API_KEY")
    )
    codex_binary = CodexEngine().resolve_binary()
    codex_available = bool(codex_binary)
    codex_model = model_config.openai_model.strip() or settings.codex_model.strip()
    if not codex_configured:
        codex_detail = "未配置 OpenAI API Key"
    elif not codex_available:
        codex_detail = "未找到 codex CLI，请安装 @openai/codex"
    else:
        codex_detail = f"已就绪（{codex_binary}）"
    engines.append(
        PluginChatEngineInfo(
            kind="codex",
            label=_ENGINE_LABELS["codex"],
            configured=codex_configured,
            available=codex_available,
            model=codex_model,
            detail=codex_detail,
        )
    )

    # 2) claude_code
    claude_token = model_config.effective_anthropic_token
    claude_endpoint = bool(
        model_config.anthropic_base_url
        or os.environ.get("ANTHROPIC_BASE_URL")
        or os.environ.get("ANTHROPIC_AUTH_TOKEN")
    )
    claude_configured = bool(claude_token and claude_endpoint)
    claude_binary = ClaudeCodeEngine().resolve_binary()
    claude_available = bool(claude_binary)
    claude_model = (
        model_config.effective_anthropic_model or settings.claude_model.strip()
    )
    if not claude_configured:
        claude_detail = "未配置 Anthropic 凭据或网关地址"
    elif not claude_available:
        claude_detail = "未找到 claude CLI，请安装 @anthropic-ai/claude-code"
    else:
        claude_detail = f"已就绪（{claude_binary}）"
    engines.append(
        PluginChatEngineInfo(
            kind="claude_code",
            label=_ENGINE_LABELS["claude_code"],
            configured=claude_configured,
            available=claude_available,
            model=claude_model,
            detail=claude_detail,
        )
    )

    # 3) builtin
    builtin_configured = bool(
        model_config.openai_api_key or settings.llm_api_key or mock_ai
    )
    builtin_model = model_config.openai_model.strip() or settings.llm_model.strip()
    if mock_ai:
        builtin_detail = "MOCK_AI 模式：返回确定性示例插件草稿"
    elif not builtin_configured:
        builtin_detail = "未配置 LLM API Key"
    else:
        builtin_detail = f"PydanticAI Agent（{builtin_model}）"
    engines.append(
        PluginChatEngineInfo(
            kind="builtin",
            label=_ENGINE_LABELS["builtin"],
            configured=builtin_configured,
            available=True,
            model=builtin_model,
            detail=builtin_detail,
        )
    )

    return engines


_PLUGIN_BUILDER_SYSTEM_PROMPT = """你是一名资深 AI Agent 插件与 Skill 架构师，负责通过多轮对话帮助用户设计可挂载的 Agent Skill 插件。

每个插件由以下部分组成：
- slug：小写英文/数字/连字符组成的唯一标识；
- name：简洁中文名称；
- description：一句话说明插件作用；
- runtime：python 或 typescript；
- plugin_md：Markdown 格式的 Skill 文档（SKILL.md），必须说明用途、输入 JSON 示例、输出 JSON 结构、所需环境变量（只写变量名，不要写真实密钥值）；
- script_code：可直接运行的脚本源码。脚本从环境变量 PLUGIN_INPUT_JSON 读取输入 JSON，并把结构化 JSON 结果打印到 stdout；
- timeout_seconds：运行超时时间（秒，3-120）；
- env_hints：所需环境变量提示（key_name / is_secret / description）。

请根据用户的描述与历史对话，给出简洁友好的中文回复（reply），并在需要给出或修改插件代码时返回完整 draft。
最终只输出一个 JSON 对象：{"reply": "...", "draft": {...} | null}。
如果用户只是提问或在讨论方案，draft 可以为 null；一旦给出或修改插件实现，必须返回完整、可直接运行的 draft。"""


def _effective_builtin_settings(
    settings: AppSettings,
    model_config: ModelConfig,
) -> dict[str, Any]:
    return {
        "api_key": model_config.openai_api_key.strip() or settings.llm_api_key.strip(),
        "base_url": model_config.openai_base_url.strip() or settings.llm_base_url.strip(),
        "model": model_config.openai_model.strip() or settings.llm_model.strip(),
        "timeout_seconds": float(settings.llm_timeout_seconds),
    }


def _build_prompt(req: PluginChatRequest) -> str:
    lines = ["以下是用户与你的多轮对话历史："]
    for msg in req.messages:
        role = "用户" if msg.role == "user" else "你（助手）"
        lines.append(f"\n[{role}]\n{msg.content.strip()}")
    if req.current_draft is not None:
        lines.append(
            "\n当前插件草稿（JSON，可能需要在用户要求下修改）：\n"
            + json.dumps(req.current_draft.model_dump(mode="json"), ensure_ascii=False, indent=2)
        )
    lines.append("\n请根据以上内容回复，并按约定输出 JSON：")
    return "\n".join(lines)


def _normalize_draft(draft: PluginDraft) -> PluginDraft:
    slug = draft.slug.strip().lower().replace(" ", "-") or "ai-plugin"
    timeout = max(3, min(int(draft.timeout_seconds or 30), 120))
    return draft.model_copy(
        update={
            "slug": slug,
            "name": draft.name.strip() or slug,
            "description": draft.description.strip(),
            "timeout_seconds": timeout,
        }
    )


async def _run_cli_chat(
    engine_kind: str,
    prompt: str,
    *,
    settings: AppSettings,
    model_config: ModelConfig,
) -> _ChatPayload:
    system_prompt = _PLUGIN_BUILDER_SYSTEM_PROMPT
    full_prompt = f"{system_prompt}\n\n{prompt}"
    if engine_kind == "codex":
        model = model_config.openai_model.strip() or settings.codex_model.strip()
        base_url = model_config.openai_base_url.strip() or settings.llm_base_url.strip()
        api_key = (
            model_config.openai_api_key.strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
        )
        wire_api = model_config.codex_wire_api
    elif engine_kind == "claude_code":
        model = model_config.effective_anthropic_model or settings.claude_model.strip()
        base_url = (
            model_config.anthropic_base_url.strip()
            or os.environ.get("ANTHROPIC_BASE_URL", "").strip()
        )
        api_key = (
            model_config.effective_anthropic_token
            or os.environ.get("ANTHROPIC_AUTH_TOKEN", "").strip()
        )
        wire_api = "responses"
    else:
        raise ValueError(f"不支持的 CLI 对话引擎: {engine_kind}")

    timeout = min(float(settings.engine_timeout_seconds), 180.0)
    cli_engine = create_cli_engine(
        engine_kind,
        model=model,
        timeout_seconds=timeout,
        base_url=base_url,
        api_key=api_key,
        wire_api=wire_api,
    )
    schema = _ChatPayload.model_json_schema()
    with tempfile.TemporaryDirectory(prefix=f"inno-scout-plugin-chat-{engine_kind}-") as tmp:
        result = await cli_engine.run_structured(
            prompt=full_prompt,
            workdir=Path(tmp),
            output_schema=schema,
            timeout_seconds=timeout,
        )
    if not result.ok or result.structured is None:
        raise ValueError(result.error or f"{engine_kind} 引擎未返回可解析的插件草稿")
    return _parse_payload(result.structured)


def _parse_payload(structured: dict[str, Any]) -> _ChatPayload:
    raw_reply = structured.get("reply")
    reply = str(raw_reply).strip() if raw_reply is not None else ""
    draft: PluginDraft | None = None
    raw_draft = structured.get("draft")
    if isinstance(raw_draft, dict) and raw_draft:
        try:
            draft = _normalize_draft(PluginDraft.model_validate(raw_draft))
        except Exception:  # noqa: BLE001 - 草稿不合法时保留回复、忽略草稿
            draft = None
    if not reply:
        reply = "已生成插件草稿。" if draft is not None else "好的。"
    return _ChatPayload(reply=reply, draft=draft)


async def _run_builtin_chat(
    prompt: str,
    *,
    settings: AppSettings,
    model_config: ModelConfig,
) -> _ChatPayload:
    from pydantic_ai import Agent

    from inno_scout.ai.factory import build_chat_model

    params = _effective_builtin_settings(settings, model_config)
    if not params["api_key"]:
        raise ValueError("内置 LLM 未配置 API Key，无法进行插件对话")
    chat_model = build_chat_model(
        api_key=params["api_key"],
        base_url=params["base_url"],
        model=params["model"],
        timeout_seconds=params["timeout_seconds"],
    )
    agent: Agent[Any, _ChatPayload] = Agent(
        model=chat_model,
        output_type=_ChatPayload,
        instructions=_PLUGIN_BUILDER_SYSTEM_PROMPT,
        retries=1,
        model_settings={"temperature": 0.2},
    )
    result = await agent.run(prompt)
    payload = result.output
    draft = _normalize_draft(payload.draft) if payload.draft is not None else None
    return _ChatPayload(reply=payload.reply.strip() or "好的。", draft=draft)


def _mock_draft(req: PluginChatRequest) -> PluginDraft:
    if req.current_draft is not None:
        base = req.current_draft
        plugin_md = base.plugin_md.strip() or _MOCK_PLUGIN_MD
        script_code = base.script_code.strip() or _MOCK_PLUGIN_SCRIPT
        return _normalize_draft(
            base.model_copy(
                update={
                    "plugin_md": plugin_md,
                    "script_code": script_code,
                }
            )
        )
    return PluginDraft(
        slug="json-echo-skill",
        name="JSON 输入回显技能",
        description="接收任意 JSON 输入并回显关键字段，适合作为可挂载 Agent Skill 的最小示例",
        runtime="python",
        plugin_md=_MOCK_PLUGIN_MD,
        script_code=_MOCK_PLUGIN_SCRIPT,
        timeout_seconds=30,
        env_hints=[
            PluginEnvHint(
                key_name="DEMO_TAG",
                is_secret=False,
                description="可选：回显结果中的附加标签",
            )
        ],
    )


_MOCK_PLUGIN_MD = """# JSON 输入回显技能 (json-echo-skill)

## 作用
接收调用方传入的 JSON payload，回显输入内容并附带可选标签，用于验证挂载与运行链路。

## 输入 (`PLUGIN_INPUT_JSON`)
```json
{
  "message": "hello"
}
```

## 输出
```json
{
  "ok": true,
  "message": "hello",
  "tag": ""
}
```

## 环境变量
- `DEMO_TAG`（可选，非敏感）：附加回显标签。
"""

_MOCK_PLUGIN_SCRIPT = """import json
import os

payload = json.loads(os.environ.get("PLUGIN_INPUT_JSON") or "{}")
print(
    json.dumps(
        {
            "ok": True,
            "message": payload.get("message", ""),
            "payload": payload,
            "tag": os.environ.get("DEMO_TAG", ""),
        },
        ensure_ascii=False,
    )
)
"""


async def chat_build_plugin(
    req: PluginChatRequest,
    settings: AppSettings,
    model_config: ModelConfig,
    *,
    mock_ai: bool = False,
) -> PluginChatResponse:
    """交互式 AI 插件构建：校验引擎后调用对应引擎返回回复与完整插件草稿。"""
    engines = list_configured_chat_engines(settings, model_config, mock_ai=mock_ai)
    by_kind = {e.kind: e for e in engines}

    requested = req.engine.strip()
    if requested:
        if requested not in by_kind:
            raise ValueError(
                f"未知的对话引擎: {requested}（可选: {', '.join(CHAT_ENGINE_ORDER)}）"
            )
        info = by_kind[requested]
        if not info.configured:
            raise ValueError(f"对话引擎 {info.label} 尚未配置：{info.detail}")
        if not info.available:
            raise ValueError(f"对话引擎 {info.label} 当前不可用：{info.detail}")
        selected = info
    else:
        selected = next((e for e in engines if e.configured and e.available), None)
        if selected is None:
            raise ValueError(
                "没有可用的对话引擎：请先配置 Codex / Claude Code 凭据或内置 LLM API Key"
            )

    if mock_ai:
        draft = _mock_draft(req)
        is_update = req.current_draft is not None
        reply = (
            "已根据你的反馈更新插件草稿，可直接保存并挂载到项目中使用。"
            if is_update
            else "已为你生成一个可直接运行的 Python 插件草稿（含 Skill 文档与输入输出契约），"
            "你可以继续提出修改意见，或直接保存并挂载到项目。"
        )
        return PluginChatResponse(reply=reply, engine_used=selected.kind, draft=draft)

    prompt = _build_prompt(req)
    if selected.kind == "builtin":
        payload = await _run_builtin_chat(
            prompt, settings=settings, model_config=model_config
        )
    else:
        payload = await _run_cli_chat(
            selected.kind,
            prompt,
            settings=settings,
            model_config=model_config,
        )
    return PluginChatResponse(
        reply=payload.reply,
        engine_used=selected.kind,
        draft=payload.draft,
    )
