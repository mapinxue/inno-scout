from __future__ import annotations

import httpx
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider


def build_chat_model(
    *,
    api_key: str,
    base_url: str,
    model: str,
    timeout_seconds: float = 45.0,
) -> OpenAIChatModel:
    """构建统一的 PydanticAI OpenAI 兼容模型（支持 DeepSeek / OpenAI / 豆包 / 内部网关）。"""
    http_client = httpx.AsyncClient(timeout=timeout_seconds)
    provider = OpenAIProvider(
        base_url=base_url,
        api_key=api_key,
        http_client=http_client,
    )
    return OpenAIChatModel(model_name=model, provider=provider)
