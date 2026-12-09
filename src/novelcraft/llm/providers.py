"""Native LangChain provider adapters and local/remote model discovery."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, Field

from novelcraft.config.settings import AppSettings, resolve_secret
from novelcraft.domain.models import ModelTarget, ProviderKind


class ProviderConfig(BaseModel):
    id: str
    name: str
    kind: ProviderKind
    base_url: str | None = None
    api_key_ref: str | None = None
    default_headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


def default_provider_presets(settings: AppSettings) -> list[ProviderConfig]:
    """Return sensible default provider entries (with Docker host.docker.internal URLs when containerized)."""
    return [
        ProviderConfig(
            id="openrouter",
            name="OpenRouter",
            kind="openrouter",
            base_url="https://openrouter.ai/api/v1",
            api_key_ref="env:OPENROUTER_API_KEY",
            default_headers={"X-Title": "NovelCraft"},
        ),
        ProviderConfig(
            id="anthropic",
            name="Anthropic",
            kind="anthropic",
            api_key_ref="env:ANTHROPIC_API_KEY",
        ),
        ProviderConfig(
            id="gemini",
            name="Google Gemini",
            kind="gemini",
            api_key_ref="env:GOOGLE_API_KEY",
        ),
        ProviderConfig(
            id="openai",
            name="OpenAI",
            kind="openai",
            api_key_ref="env:OPENAI_API_KEY",
        ),
        ProviderConfig(
            id="ollama",
            name="Ollama (Local)",
            kind="ollama",
            base_url=settings.default_ollama_url(),
        ),
        ProviderConfig(
            id="lmstudio",
            name="LM Studio (Local)",
            kind="lmstudio",
            base_url=settings.default_lmstudio_url(),
        ),
    ]


def build_chat_model(
    provider: ProviderConfig,
    target: ModelTarget,
    *,
    env: dict[str, str] | None = None,
    timeout_s: float = 120.0,
) -> Any:
    """Instantiate the native LangChain chat model for the given provider and target."""
    api_key = resolve_secret(provider.api_key_ref, env=env)
    extra = dict(target.extra_params)
    temp = target.temperature if target.temperature is not None else 0.7

    if provider.kind == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=target.model_id,
            api_key=api_key,
            max_tokens=target.max_output_tokens,
            temperature=temp,
            timeout=timeout_s,
            **extra,
        )

    if provider.kind == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=target.model_id,
            google_api_key=api_key,
            max_output_tokens=target.max_output_tokens,
            temperature=temp,
            timeout=timeout_s,
            **extra,
        )

    if provider.kind == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=target.model_id,
            base_url=provider.base_url or "http://localhost:11434",
            temperature=temp,
            num_ctx=target.context_window,
            num_predict=target.max_output_tokens,
            **extra,
        )

    # openai, openrouter, lmstudio, openai_compat all run over native langchain-openai
    from langchain_openai import ChatOpenAI

    headers = dict(provider.default_headers)
    if provider.kind == "openrouter":
        headers.setdefault("HTTP-Referer", "https://github.com/novelcraft")
        headers.setdefault("X-Title", "NovelCraft")
        base_url = provider.base_url or "https://openrouter.ai/api/v1"
    elif provider.kind == "lmstudio":
        base_url = provider.base_url or "http://localhost:1234/v1"
    else:
        base_url = provider.base_url

    kwargs: dict[str, Any] = {
        "model": target.model_id,
        "api_key": api_key or ("local-no-key" if provider.kind in ("lmstudio", "openai_compat") else None),
        "max_tokens": target.max_output_tokens,
        "temperature": temp,
        "timeout": timeout_s,
        "default_headers": headers or None,
        **extra,
    }
    if base_url:
        kwargs["base_url"] = base_url
    return ChatOpenAI(**kwargs)


def build_embedding_model(
    provider: ProviderConfig,
    target: ModelTarget,
    *,
    env: dict[str, str] | None = None,
) -> Any:
    """Instantiate the native LangChain embeddings client for the given provider."""
    api_key = resolve_secret(provider.api_key_ref, env=env)
    if provider.kind == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(
            model=target.model_id,
            base_url=provider.base_url or "http://localhost:11434",
        )
    if provider.kind == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model=target.model_id,
            google_api_key=api_key,
        )

    from langchain_openai import OpenAIEmbeddings

    kwargs: dict[str, Any] = {
        "model": target.model_id,
        "api_key": api_key or ("local-no-key" if provider.kind in ("lmstudio", "openai_compat") else None),
    }
    if provider.base_url:
        kwargs["base_url"] = provider.base_url
    return OpenAIEmbeddings(**kwargs)


async def discover_provider_models(
    provider: ProviderConfig,
    *,
    env: dict[str, str] | None = None,
    timeout_s: float = 10.0,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Test provider connectivity and discover available models (especially Ollama & LMStudio)."""
    api_key = resolve_secret(provider.api_key_ref, env=env)
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=timeout_s)
    try:
        if provider.kind == "ollama":
            base = (provider.base_url or "http://localhost:11434").rstrip("/")
            resp = await client.get(f"{base}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = [m["name"] for m in data.get("models", []) if isinstance(m, dict) and "name" in m]
            return {"ok": True, "provider_id": provider.id, "models": models, "message": f"Found {len(models)} Ollama models."}

        if provider.kind in ("lmstudio", "openai_compat", "openrouter", "openai"):
            default_base = {
                "lmstudio": "http://localhost:1234/v1",
                "openrouter": "https://openrouter.ai/api/v1",
                "openai": "https://api.openai.com/v1",
                "openai_compat": "",
            }[provider.kind]
            base = (provider.base_url or default_base).rstrip("/")
            if not base:
                return {"ok": False, "provider_id": provider.id, "models": [], "message": "Base URL is required."}
            headers = dict(provider.default_headers)
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            resp = await client.get(f"{base}/models", headers=headers)
            resp.raise_for_status()
            data = resp.json()
            raw_list = data.get("data", []) if isinstance(data, dict) else []
            models = [m["id"] for m in raw_list if isinstance(m, dict) and "id" in m]
            return {"ok": True, "provider_id": provider.id, "models": models[:200], "message": f"Discovered {len(models)} models."}

        if provider.kind == "anthropic":
            if not api_key:
                return {"ok": False, "provider_id": provider.id, "models": [], "message": "Anthropic API key not configured."}
            resp = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            )
            resp.raise_for_status()
            models = [m["id"] for m in resp.json().get("data", []) if isinstance(m, dict) and "id" in m]
            return {"ok": True, "provider_id": provider.id, "models": models, "message": f"Connected ({len(models)} Anthropic models)."}

        if provider.kind == "gemini":
            if not api_key:
                return {"ok": False, "provider_id": provider.id, "models": [], "message": "Google Gemini API key not configured."}
            resp = await client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": api_key},
            )
            resp.raise_for_status()
            models = [
                m["name"].removeprefix("models/")
                for m in resp.json().get("models", [])
                if isinstance(m, dict) and "name" in m
            ]
            return {"ok": True, "provider_id": provider.id, "models": models[:100], "message": f"Connected ({len(models)} Gemini models)."}

        return {"ok": False, "provider_id": provider.id, "models": [], "message": f"Unsupported provider kind: {provider.kind}"}
    except Exception as exc:
        return {"ok": False, "provider_id": provider.id, "models": [], "message": f"Connection failed: {exc}"}
    finally:
        if own_client:
            await client.aclose()
