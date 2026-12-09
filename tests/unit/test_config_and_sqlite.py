"""Unit tests for Issue 01: config, secret masking, and SQLite operational store."""

from __future__ import annotations

from pathlib import Path

from novelcraft.config import AppSettings, LangfuseConfig, mask_secret, resolve_secret
from novelcraft.storage.sqlite import OperationalStore


def test_secret_masking_and_resolution() -> None:
    assert mask_secret(None) is None
    assert mask_secret("short") == "****"
    assert mask_secret("sk-ant-api03-1234567890abcdef") == "sk-a...cdef"
    assert mask_secret("env:OPENAI_API_KEY") == "env:OPENAI_API_KEY"

    env = {"OPENAI_API_KEY": "sk-test-secret-9999"}
    assert resolve_secret("env:OPENAI_API_KEY", env=env) == "sk-test-secret-9999"
    assert resolve_secret("env:MISSING_KEY", env=env) is None
    assert resolve_secret("raw-token", env=env) == "raw-token"


def test_docker_default_local_urls() -> None:
    local = AppSettings(NOVELCRAFT_IN_DOCKER=False)
    assert local.default_ollama_url() == "http://localhost:11434"
    assert local.default_lmstudio_url() == "http://localhost:1234/v1"

    dockerized = AppSettings(NOVELCRAFT_IN_DOCKER=True)
    assert dockerized.default_ollama_url() == "http://host.docker.internal:11434"
    assert dockerized.default_lmstudio_url() == "http://host.docker.internal:1234/v1"


def test_operational_store_crud(tmp_path: Path) -> None:
    store = OperationalStore(tmp_path / "novelcraft.db")

    # Projects
    proj = store.upsert_project(
        project_id="proj-1",
        slug="sky-island",
        title="Sky Island",
        root_path=str(tmp_path / "stories" / "sky-island"),
        neo4j_database="nc_sky_island",
        git_auto_commit=True,
        auto_approve_minor=False,
    )
    assert proj["slug"] == "sky-island"
    assert proj["git_auto_commit"] is True
    assert len(store.list_projects()) == 1

    # Providers mask secrets by default
    prov = store.upsert_provider(
        provider_id="openrouter",
        name="OpenRouter",
        kind="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key_ref="sk-or-v1-secret12345678",
    )
    assert "api_key_ref" not in prov
    assert prov["api_key_masked"] == "sk-o...5678"
    prov_full = store.get_provider("openrouter", include_secret=True)
    assert prov_full is not None and prov_full["api_key_ref"] == "sk-or-v1-secret12345678"

    # Model slots
    slot = store.set_model_slot(
        slot_name="drafter",
        chain=[{"provider_id": "openrouter", "model_id": "anthropic/claude-sonnet-4", "context_window": 200000}],
    )
    assert slot["slot_name"] == "drafter"
    assert len(store.list_model_slots()) == 1

    # Runs & LLM telemetry
    run = store.upsert_run(
        run_id="run-1",
        thread_id="thread-1",
        project_id="proj-1",
        graph_name="scene_pipeline",
        status="running",
        input_data={"scene_id": "sc-1"},
    )
    assert run["status"] == "running"
    ev_id = store.record_llm_event(
        run_id="run-1",
        project_id="proj-1",
        slot_name="drafter",
        node_name="draft_scene",
        provider_id="openrouter",
        model_id="anthropic/claude-sonnet-4",
        status="fallback",
        failure_kind="rate_limit",
        fallback_to_model="ollama/qwen2.5:14b",
        repacked_context=True,
    )
    assert ev_id > 0
    events = store.list_llm_events(run_id="run-1")
    assert len(events) == 1 and events[0]["repacked_context"] == 1

    # Delivered snapshots & sync hashes
    store.save_delivered_snapshot(
        project_id="proj-1",
        scene_id="sc-1",
        chapter_number=1,
        scene_number=1,
        delivered_text="Draft text.",
        delivered_hash="abc123",
    )
    assert store.get_delivered_snapshot("proj-1", "sc-1")["delivered_hash"] == "abc123"
    assert store.delete_delivered_snapshot("proj-1", "sc-1") is True

    store.set_sync_hash("proj-1", "kb/characters/hero.md", "deadbeef")
    assert store.get_sync_hashes("proj-1") == {"kb/characters/hero.md": "deadbeef"}

    # Langfuse config
    lf = LangfuseConfig(
        enabled=True,
        public_key="pk-lf-1234567890",
        secret_key_ref="sk-lf-abcdefghijkl",
        base_url="http://localhost:3000",
    )
    store.save_langfuse_config(lf)
    loaded = store.load_langfuse_config()
    assert loaded.enabled is True
    assert loaded.to_safe_dict()["secret_key_masked"] == "sk-l...ijkl"
