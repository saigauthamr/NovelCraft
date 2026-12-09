"""Multi-provider LLM adapters, semantic ModelRouter, and automatic fallback."""

from novelcraft.llm.providers import (
    ProviderConfig,
    build_chat_model,
    build_embedding_model,
    default_provider_presets,
    discover_provider_models,
)
from novelcraft.llm.router import (
    CircuitBreaker,
    FailureKind,
    ModelRouter,
    ModelRoutingError,
    RoutedResponse,
    classify_exception,
    detect_content_refusal,
)

__all__ = [
    "CircuitBreaker",
    "FailureKind",
    "ModelRouter",
    "ModelRoutingError",
    "ProviderConfig",
    "RoutedResponse",
    "build_chat_model",
    "build_embedding_model",
    "classify_exception",
    "default_provider_presets",
    "detect_content_refusal",
    "discover_provider_models",
]
