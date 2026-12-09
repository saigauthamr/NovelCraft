"""Unit tests for Issue 11: FastAPI HTTP + SSE server, masked secrets, and interrupt/resume."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from novelcraft.api import create_app
from novelcraft.config import AppSettings
from novelcraft.domain import ModelTarget
from novelcraft.kb import InMemoryKnowledgeBase
from novelcraft.llm import ModelRouter, ProviderConfig


@dataclass
class _FakeResp:
    content: str
    response_metadata: dict[str, Any]
    usage_metadata: dict[str, Any]


class _FakeModel:
    async def ainvoke(self, messages: list[Any], config: Any = None) -> _FakeResp:
        txt = "\n".join(str(getattr(m, "content", m)) for m in messages)
        if "Audit this drafted scene" in txt:
            return _FakeResp(content=json.dumps({"alive_elements": ["Salt air"], "findings": []}), response_metadata={}, usage_metadata={})
        if "Extract structured Story Bible" in txt:
            return _FakeResp(
                content=json.dumps(
                    {
                        "scene_summary": "Mara arrives at Pier Seven.",
                        "candidate_facts": [
                            {
                                "tier": "major",
                                "entity_kind": "Character",
                                "subject_name": "Mara",
                                "predicate": "",
                                "value": "Captain",
                                "summary": "Mara is a harbor smuggler.",
                            }
                        ],
                        "proposed_voice_rules": [],
                    }
                ),
                response_metadata={},
                usage_metadata={},
            )
        return _FakeResp(content="Salt air stung Mara's cheeks on Pier Seven.", response_metadata={}, usage_metadata={})


async def test_fastapi_end_to_end_scene_run_and_masked_secrets(tmp_path: Path) -> None:
    settings = AppSettings(
        NOVELCRAFT_DATA_DIR=tmp_path / "data",
        NOVELCRAFT_PROJECTS_DIR=tmp_path / "projects",
    )

    def router_factory(store: Any, obs: Any) -> ModelRouter:
        providers = {"fake": ProviderConfig(id="fake", name="Fake", kind="openai_compat", base_url="http://fake")}
        chain = [ModelTarget(provider_id="fake", model_id="fake-1", context_window=32_000)]
        slots = {(None, s, None): chain for s in ("planner", "drafter", "critic", "reviser", "extractor")}
        return ModelRouter(
            providers=providers,
            slots=slots,
            store=store,
            observability=obs,
            chat_model_factory=lambda _p, _t: _FakeModel(),
        )

    app = create_app(
        settings,
        kb_factory=lambda pid, _db: InMemoryKnowledgeBase(pid),
        router_factory=router_factory,
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Health
            h = await client.get("/api/health")
            assert h.status_code == 200
            assert h.json()["craft_registry"]["checks"] > 200

            # Provider secret masking
            p_res = await client.post(
                "/api/providers",
                json={
                    "id": "openrouter",
                    "name": "OpenRouter",
                    "kind": "openrouter",
                    "base_url": "https://openrouter.ai/api/v1",
                    "api_key_ref": "sk-or-v1-supersecret9999",
                },
            )
            assert p_res.status_code == 201
            assert "supersecret" not in p_res.text
            assert p_res.json()["api_key_masked"] == "sk-o...9999"

            # Langfuse secret masking
            lf_res = await client.put(
                "/api/observability/langfuse",
                json={
                    "enabled": True,
                    "public_key": "pk-lf-1234567890",
                    "secret_key_ref": "sk-lf-verysecret1234",
                    "base_url": "http://localhost:3000",
                },
            )
            assert lf_res.status_code == 200
            assert "verysecret" not in lf_res.text
            assert lf_res.json()["secret_key_masked"] == "sk-l...1234"

            # Create project, chapter, scene
            proj = (await client.post("/api/projects", json={"title": "Harbor Tales"})).json()
            pid = proj["id"]
            await client.post(f"/api/projects/{pid}/chapters", json={"number": 1, "title": "Fog"})
            sc = (
                await client.post(
                    f"/api/projects/{pid}/scenes",
                    json={"chapter_number": 1, "scene_number": 1, "title": "Pier Seven", "rough_draft": "Mara arrives."},
                )
            ).json()

            # Start scene_pipeline run
            run = (
                await client.post(
                    f"/api/projects/{pid}/runs/scene_pipeline",
                    json={
                        "input": {
                            "scene_id": sc["id"],
                            "chapter_number": 1,
                            "scene_number": 1,
                            "global_seq": 1,
                            "scene_title": "Pier Seven",
                            "rough_draft": "Mara arrives at Pier Seven.",
                            "mode": "quick",
                        }
                    },
                )
            ).json()
            run_id = run["run_id"]

            # Wait for interrupt #1 (human_review)
            for _ in range(50):
                state = (await client.get(f"/api/runs/{run_id}")).json()
                if state["status"] == "interrupted":
                    break
                await asyncio.sleep(0.05)
            assert state["status"] == "interrupted"
            assert state["interrupt"]["gate"] == "human_review"

            # Resume #1: Accept prose -> interrupt #2 (kb_approval)
            await client.post(
                f"/api/runs/{run_id}/resume",
                json={"payload": {"decision": "accept", "edited_text": state["interrupt"]["draft_text"]}},
            )
            for _ in range(50):
                state2 = (await client.get(f"/api/runs/{run_id}")).json()
                if state2["status"] == "interrupted" and state2["interrupt"]["gate"] == "kb_approval":
                    break
                await asyncio.sleep(0.05)
            assert state2["interrupt"]["gate"] == "kb_approval"
            fact_ids = [c["id"] for c in state2["interrupt"]["candidate_facts"]]

            # Resume #2: Approve KB updates -> completed
            await client.post(
                f"/api/runs/{run_id}/resume",
                json={"payload": {"approved_fact_ids": fact_ids}},
            )
            for _ in range(50):
                state3 = (await client.get(f"/api/runs/{run_id}")).json()
                if state3["status"] == "completed":
                    break
                await asyncio.sleep(0.05)
            assert state3["status"] == "completed"
            assert state3["output"]["commit_result"]["committed_facts"] == 1

            # Verify entity persisted in KB API & story-next responds
            ents = (await client.get(f"/api/projects/{pid}/kb/entities")).json()
            assert any(e["name"] == "Mara" for e in ents)
            nxt = (await client.get(f"/api/projects/{pid}/next")).json()
            assert nxt["stats"]["scenes_accepted"] == 1
