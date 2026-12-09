"""Unit tests for Issue 04: ModelRouter fallback triggers, circuit breaker, discovery, & Langfuse."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from novelcraft.config import LangfuseConfig
from novelcraft.domain import ModelTarget
from novelcraft.llm import (
    CircuitBreaker,
    ModelRouter,
    ProviderConfig,
    detect_content_refusal,
    discover_provider_models,
)
from novelcraft.observability import ObservabilityManager
from novelcraft.storage.sqlite import OperationalStore


@dataclass
class _FakeResponse:
    content: str
    response_metadata: dict[str, Any]
    usage_metadata: dict[str, Any]


class _FakeChatModel:
    def __init__(self, behavior: Any) -> None:
        self.behavior = behavior
        self.calls = 0

    async def ainvoke(self, messages: list[Any], config: Any = None) -> _FakeResponse:
        self.calls += 1
        return self.behavior(messages, self.calls)


class _ExtractionSchema(BaseModel):
    character: str
    mood: str


def _make_providers() -> dict[str, ProviderConfig]:
    return {
        "anthropic": ProviderConfig(id="anthropic", name="Anthropic", kind="anthropic", api_key_ref="sk-fake"),
        "openrouter": ProviderConfig(id="openrouter", name="OpenRouter", kind="openrouter", api_key_ref="sk-fake"),
        "ollama": ProviderConfig(id="ollama", name="Ollama", kind="ollama", base_url="http://localhost:11434"),
    }


def test_content_refusal_detection() -> None:
    assert detect_content_refusal("I'm sorry, I cannot assist with writing that battle scene.") is True
    assert detect_content_refusal("Safe text", {"finish_reason": "SAFETY"}) is True
    assert detect_content_refusal("He gripped the sword and stepped into the storm.") is False


async def test_router_extracts_multimodal_content_blocks_without_thinking() -> None:
    def factory(_provider: ProviderConfig, _target: ModelTarget) -> _FakeChatModel:
        return _FakeChatModel(
            lambda _m, _c: _FakeResponse(
                content=[
                    {"type": "thinking", "thinking": "internal chain of thought"},
                    {"type": "text", "text": "Clean scene prose."},
                ],  # type: ignore[arg-type]
                response_metadata={"finish_reason": "stop"},
                usage_metadata={},
            )
        )

    router = ModelRouter(
        providers=_make_providers(),
        slots={(None, "drafter", None): [ModelTarget(provider_id="anthropic", model_id="m1", context_window=64_000)]},
        chat_model_factory=factory,
    )
    res = await router.ainvoke("drafter", lambda _b: [HumanMessage(content="Draft")])
    assert res.content == "Clean scene prose."


async def test_router_fallback_on_refusal_rate_limit_and_repacks_context(tmp_path: Path) -> None:
    store = OperationalStore(tmp_path / "nc.db")
    seen_budgets: list[int] = []
    events: list[dict[str, Any]] = []

    def factory(provider: ProviderConfig, target: ModelTarget) -> _FakeChatModel:
        if provider.id == "anthropic":
            return _FakeChatModel(
                lambda _m, _c: _FakeResponse(
                    content="I'm sorry, but I cannot generate violence in this scene.",
                    response_metadata={"finish_reason": "stop"},
                    usage_metadata={},
                )
            )
        if provider.id == "openrouter":
            def raise_429(_m: Any, _c: int) -> Any:
                raise RuntimeError("HTTP 429 rate limit exceeded")

            return _FakeChatModel(raise_429)
        return _FakeChatModel(
            lambda _m, _c: _FakeResponse(
                content="Rain hammered the deck as Mara drew the flare pistol.",
                response_metadata={"finish_reason": "stop"},
                usage_metadata={"input_tokens": 120, "output_tokens": 14},
            )
        )

    router = ModelRouter(
        providers=_make_providers(),
        slots={
            (None, "drafter", None): [
                ModelTarget(provider_id="anthropic", model_id="claude-sonnet", context_window=200_000),
                ModelTarget(provider_id="openrouter", model_id="deepseek/v3", context_window=128_000),
                ModelTarget(provider_id="ollama", model_id="qwen2.5:14b", context_window=16_000),
            ]
        },
        store=store,
        chat_model_factory=factory,
        rate_limit_retry_delay_s=0.001,
    )

    def build_msgs(budget: int) -> list[Any]:
        seen_budgets.append(budget)
        return [HumanMessage(content=f"Draft scene with budget {budget}")]

    res = await router.ainvoke(
        "drafter",
        build_msgs,
        project_id="p1",
        node_name="draft_scene",
        run_id="run-1",
        on_event=events.append,
    )
    assert res.provider_id == "ollama"
    assert res.repacked_context is True
    assert seen_budgets == [200_000, 128_000, 16_000]
    assert len(events) == 2
    assert events[0]["failure_kind"] == "content_refusal"
    assert events[1]["failure_kind"] == "rate_limit"
    assert events[1]["will_repack_context"] is True

    # Telemetry recorded in SQLite
    rows = store.list_llm_events(run_id="run-1")
    assert len(rows) == 3
    assert rows[-1]["status"] == "success"
    assert rows[-1]["repacked_context"] == 1


async def test_router_structured_schema_repair_and_fallback() -> None:
    def factory(provider: ProviderConfig, target: ModelTarget) -> _FakeChatModel:
        if provider.id == "anthropic":
            # Always emits invalid JSON -> exhausts retries -> falls back
            return _FakeChatModel(lambda _m, _c: _FakeResponse(content="not json at all", response_metadata={}, usage_metadata={}))
        return _FakeChatModel(
            lambda _m, _c: _FakeResponse(
                content='```json\n{"character": "Jonah", "mood": "tense"}\n```',
                response_metadata={},
                usage_metadata={},
            )
        )

    router = ModelRouter(
        providers=_make_providers(),
        slots={
            (None, "extractor", None): [
                ModelTarget(provider_id="anthropic", model_id="bad-json", context_window=100_000),
                ModelTarget(provider_id="ollama", model_id="good-json", context_window=32_000),
            ]
        },
        chat_model_factory=factory,
    )
    parsed, meta = await router.ainvoke_structured(
        "extractor",
        _ExtractionSchema,
        lambda _b: [HumanMessage(content="Extract mood")],
        max_schema_retries=1,
    )
    assert parsed.character == "Jonah"
    assert parsed.mood == "tense"
    assert meta.provider_id == "ollama"


def test_circuit_breaker_opens_and_recovers() -> None:
    cb = CircuitBreaker(failure_threshold=2, cooldown_seconds=30.0)
    assert cb.is_open("ollama", "m1", now=0.0) is False
    cb.record_failure("ollama", "m1", now=0.0)
    assert cb.is_open("ollama", "m1", now=1.0) is False
    cb.record_failure("ollama", "m1", now=2.0)
    assert cb.is_open("ollama", "m1", now=10.0) is True
    # Cooldown expired -> half-open probe permitted
    assert cb.is_open("ollama", "m1", now=33.0) is False
    cb.record_success("ollama", "m1")
    assert cb.is_open("ollama", "m1", now=34.0) is False


async def test_provider_discovery_ollama_and_lmstudio() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:14b"}, {"name": "nomic-embed-text"}]})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "mistral-nemo-12b"}]})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        ol = await discover_provider_models(
            ProviderConfig(id="ollama", name="Ollama", kind="ollama", base_url="http://localhost:11434"),
            http_client=client,
        )
        assert ol["ok"] is True
        assert "qwen2.5:14b" in ol["models"]

        lms = await discover_provider_models(
            ProviderConfig(id="lmstudio", name="LMStudio", kind="lmstudio", base_url="http://localhost:1234/v1"),
            http_client=client,
        )
        assert lms["ok"] is True
        assert lms["models"] == ["mistral-nemo-12b"]


def test_observability_noop_when_unconfigured() -> None:
    obs = ObservabilityManager(LangfuseConfig(enabled=False))
    assert obs.enabled is False
    assert obs.get_langchain_callbacks() == []
    assert obs.build_trace_url("tr-1") is None
    assert obs.record_score(trace_id="tr-1", name="habits", value=0.5) is False
    with obs.span("test.span") as ctx:
        ctx["output"] = "ok"
    assert obs.test_connection()["configured"] is False
