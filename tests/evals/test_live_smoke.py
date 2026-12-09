"""Opt-in live LLM smoke evaluations (skipped unless NOVELCRAFT_RUN_LIVE_EVALS=1)."""

from __future__ import annotations

import os

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from novelcraft.config import AppSettings
from novelcraft.craft import analyze_prose_habits
from novelcraft.domain import ModelTarget
from novelcraft.llm import ModelRouter, ProviderConfig
from novelcraft.observability import ObservabilityManager

pytestmark = pytest.mark.live_eval


@pytest.mark.skipif(
    os.environ.get("NOVELCRAFT_RUN_LIVE_EVALS") != "1",
    reason="Set NOVELCRAFT_RUN_LIVE_EVALS=1 to run live LLM smoke evals",
)
async def test_live_prose_habit_smoke_eval() -> None:
    settings = AppSettings()
    obs = ObservabilityManager(settings.langfuse_from_env())
    provider_kind = os.environ.get("NOVELCRAFT_EVAL_PROVIDER", "openrouter")
    model_id = os.environ.get("NOVELCRAFT_EVAL_MODEL", "openai/gpt-4o-mini")
    key_env = {
        "openrouter": "env:OPENROUTER_API_KEY",
        "openai": "env:OPENAI_API_KEY",
        "anthropic": "env:ANTHROPIC_API_KEY",
        "gemini": "env:GOOGLE_API_KEY",
        "ollama": None,
    }.get(provider_kind, "env:OPENROUTER_API_KEY")

    router = ModelRouter(
        providers={
            "eval": ProviderConfig(
                id="eval",
                name="Eval Provider",
                kind=provider_kind,  # type: ignore[arg-type]
                base_url="https://openrouter.ai/api/v1" if provider_kind == "openrouter" else None,
                api_key_ref=key_env,
            )
        },
        slots={(None, "drafter", None): [ModelTarget(provider_id="eval", model_id=model_id, context_window=32_000)]},
        observability=obs,
    )
    res = await router.ainvoke(
        "drafter",
        lambda _b: [
            SystemMessage(content="Write a grounded 150-word scene in close third person past tense. Avoid AI cliches."),
            HumanMessage(content="Mara checks the harbor fog for a missing ferry."),
        ],
        run_id="live-smoke-eval",
    )
    habits = analyze_prose_habits(res.content)
    obs.record_score(trace_id="live-smoke-eval", name="live_eval_habit_density", value=habits.density_per_1k)
    obs.flush()
    assert habits.word_count >= 60
    assert habits.counts["ai_cliches"] == 0
