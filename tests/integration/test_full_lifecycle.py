"""Issue 14: Full-lifecycle end-to-end integration test against live DozerDB."""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from novelcraft.context import ContextPacker
from novelcraft.craft import CraftRegistry
from novelcraft.domain import ModelTarget, OwnershipPreset
from novelcraft.graphs import (
    GraphRuntime,
    build_adopt_sync_graph,
    build_planning_graph,
    build_scene_pipeline_graph,
)
from novelcraft.kb import KnowledgeBaseRepository, Neo4jConnectionManager
from novelcraft.llm import ModelRouter, ProviderConfig
from novelcraft.storage.markdown import MarkdownProjectStore
from novelcraft.storage.sqlite import OperationalStore

pytestmark = pytest.mark.neo4j


@dataclass
class _FakeResp:
    content: str
    response_metadata: dict[str, Any]
    usage_metadata: dict[str, Any]


class _RefusingModel:
    async def ainvoke(self, messages: list[Any], config: Any = None) -> _FakeResp:
        return _FakeResp(
            content="I'm sorry, I cannot assist with writing that combat scene.",
            response_metadata={"finish_reason": "SAFETY"},
            usage_metadata={},
        )


class _LifecycleModel:
    def __init__(self, seen_prompts: list[str]) -> None:
        self.seen_prompts = seen_prompts

    async def ainvoke(self, messages: list[Any], config: Any = None) -> _FakeResp:
        prompt = "\n".join(str(getattr(m, "content", m)) for m in messages)
        self.seen_prompts.append(prompt)

        if "Extract Story Bible entities" in prompt:
            return _FakeResp(
                content=json.dumps(
                    {
                        "entities": [
                            {
                                "kind": "Character",
                                "name": "Jonah",
                                "aliases": ["JoJo"],
                                "summary": "Seventeen-year-old traveler in Johto.",
                                "kb_path": "kb/characters/jonah.md",
                            }
                        ],
                        "voice_summary": "Grounded close third person with sparse dry humor.",
                    }
                ),
                response_metadata={},
                usage_metadata={},
            )

        if "You are NovelCraft's story planner" in prompt:
            return _FakeResp(
                content=json.dumps(
                    {
                        "markdown_document": "# Chapter 2 · The Money Grind\n\n1. Forest Edge\n2. Campfire\n",
                        "chapter_title": "The Money Grind",
                        "scenes": [
                            {
                                "scene_number": 1,
                                "title": "Forest Edge",
                                "rough_draft": "Jonah forages herbs and rescues an abandoned guitar.",
                                "pov_character": "Jonah",
                            },
                            {
                                "scene_number": 2,
                                "title": "Campfire",
                                "rough_draft": "Jonah tunes the guitar beside the fire.",
                                "pov_character": "Jonah",
                            },
                        ],
                        "promises": [
                            {
                                "code": "P02",
                                "description": "Jonah's rescued guitar sparks his wartime music",
                                "planted_in": "Ch 2",
                                "status": "planted",
                            }
                        ],
                    }
                ),
                response_metadata={},
                usage_metadata={},
            )

        if "Audit this drafted scene" in prompt:
            return _FakeResp(
                content=json.dumps({"alive_elements": ["Cedar sap scent"], "findings": []}),
                response_metadata={},
                usage_metadata={},
            )

        if "Extract structured Story Bible" in prompt:
            if "RETCONNED" in prompt:
                return _FakeResp(
                    content=json.dumps(
                        {
                            "scene_summary": "Jonah flees the Ursaring empty-handed.",
                            "candidate_facts": [
                                {
                                    "tier": "major",
                                    "entity_kind": "StateAssertion",
                                    "subject_name": "Jonah",
                                    "predicate": "LOCATION",
                                    "value": "South Gate Trail",
                                    "summary": "Jonah retreated to South Gate Trail.",
                                }
                            ],
                            "proposed_voice_rules": [],
                        }
                    ),
                    response_metadata={},
                    usage_metadata={},
                )
            if "Campfire" in prompt:
                return _FakeResp(
                    content=json.dumps(
                        {
                            "scene_summary": "Jonah plays chords at camp.",
                            "candidate_facts": [
                                {
                                    "tier": "minor",
                                    "entity_kind": "StateAssertion",
                                    "subject_name": "Jonah",
                                    "predicate": "MOOD",
                                    "value": "Sleepy",
                                    "summary": "Jonah feels sleepy.",
                                }
                            ],
                            "proposed_voice_rules": [],
                        }
                    ),
                    response_metadata={},
                    usage_metadata={},
                )
            return _FakeResp(
                content=json.dumps(
                    {
                        "scene_summary": "Jonah rescues a battered acoustic guitar from Ilex Forest.",
                        "candidate_facts": [
                            {
                                "tier": "major",
                                "entity_kind": "StateAssertion",
                                "subject_name": "Jonah",
                                "predicate": "POSSESSES",
                                "value": "Rescued Acoustic Guitar",
                                "summary": "Jonah possesses the rescued acoustic guitar.",
                            },
                            {
                                "tier": "minor",
                                "entity_kind": "StateAssertion",
                                "subject_name": "Jonah",
                                "predicate": "MOOD",
                                "value": "Sleepy",
                                "summary": "Jonah feels sleepy.",
                            },
                        ],
                        "proposed_voice_rules": ["Keep narration grounded in physical texture."],
                    }
                ),
                response_metadata={},
                usage_metadata={},
            )

        return _FakeResp(
            content="Cedar sap clung to Jonah's boots as he lifted the battered guitar from the fern hollow.",
            response_metadata={},
            usage_metadata={},
        )


async def test_full_lifecycle_against_live_dozerdb(tmp_path: Path) -> None:
    uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    password = os.environ.get("NEO4J_PASSWORD", "novelcraft_dev_password")
    mgr = Neo4jConnectionManager(uri=uri, user=user, password=password, requested_mode="auto")

    deadline = time.time() + 25.0
    while time.time() < deadline and not mgr.verify_connectivity():
        time.sleep(0.5)
    if not mgr.verify_connectivity():
        pytest.skip("DozerDB not reachable")

    suffix = uuid4().hex[:8]
    project_id = f"e2e_{suffix}"
    db_name = f"nce2e{suffix}"

    # Prepare a real Git-backed fiction-craft-skills-layout fixture directory
    story_dir = tmp_path / "story_repo"
    story_dir.mkdir()
    subprocess.run(["git", "-C", str(story_dir), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(story_dir), "config", "user.name", "Author"], check=True)
    subprocess.run(["git", "-C", str(story_dir), "config", "user.email", "author@example.com"], check=True)

    md_store = MarkdownProjectStore(story_dir)
    md_store.scaffold("Revolution Test", OwnershipPreset(plan="ai", draft="ai", revise="ai"))
    md_store.write_text("kb/characters/jonah.md", "# Jonah\n- Seventeen-year-old traveler.\n")
    md_store.write_text("work/drafts/chapter-1-boats.md", "# Chapter 1: Boats\n\nSalt wind hit the deck.\n")

    store = OperationalStore(tmp_path / "nc.db")
    kb = KnowledgeBaseRepository(mgr, project_id=project_id, database_name=db_name)
    seen_prompts: list[str] = []
    fallback_events: list[dict[str, Any]] = []

    try:
        assert mgr.resolve_isolation_mode() == "database"
        kb.bootstrap_schema()
        kb.upsert_story(title="Revolution Test", slug=f"rev-{suffix}")

        providers = {
            "primary_cloud": ProviderConfig(id="primary_cloud", name="Cloud", kind="anthropic", api_key_ref="sk-fake"),
            "local_ollama": ProviderConfig(id="local_ollama", name="Ollama", kind="ollama", base_url="http://localhost:11434"),
        }
        drafter_chain = [
            ModelTarget(provider_id="primary_cloud", model_id="strict-cloud", context_window=200_000),
            ModelTarget(provider_id="local_ollama", model_id="local-writer", context_window=16_000),
        ]
        standard_chain = [ModelTarget(provider_id="local_ollama", model_id="local-writer", context_window=32_000)]

        def chat_factory(provider: ProviderConfig, _target: ModelTarget) -> Any:
            if provider.id == "primary_cloud":
                return _RefusingModel()
            return _LifecycleModel(seen_prompts)

        router = ModelRouter(
            providers=providers,
            slots={
                (None, "drafter", None): drafter_chain,
                (None, "planner", None): standard_chain,
                (None, "critic", None): standard_chain,
                (None, "reviser", None): standard_chain,
                (None, "extractor", None): standard_chain,
            },
            store=store,
            chat_model_factory=chat_factory,
        )
        reg = CraftRegistry.load_default()
        packer = ContextPacker(kb=kb, md_store=md_store, craft_registry=reg)

        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "checkpoints.db")) as saver:
            rt = GraphRuntime(
                project_id=project_id,
                kb=kb,
                md_store=md_store,
                store=store,
                router=router,
                craft_registry=reg,
                packer=packer,
                checkpointer=saver,
                git_auto_commit=True,
                event_sink=lambda ev: fallback_events.append(ev) if ev.get("type") == "model.fallback" else None,
            )

            # 1. Adopt existing fixture repo
            adopt_g = build_adopt_sync_graph(rt)
            cfg_a = rt.build_config(thread_id="th-adopt", run_id="run-adopt", graph_name="adopt_sync")
            a1 = await adopt_g.ainvoke({"run_id": "run-adopt", "mode": "adopt"}, config=cfg_a)
            assert "__interrupt__" in a1
            a2 = await adopt_g.ainvoke(Command(resume={"approved": True}), config=cfg_a)
            assert a2["commit_summary"]["entities_committed"] == 1
            assert md_store.exists("work/adopt/provenance.md")

            # 2. Plan Chapter 2 with two Scenes
            plan_g = build_planning_graph(rt)
            cfg_p = rt.build_config(thread_id="th-plan", run_id="run-plan", graph_name="planning")
            await plan_g.ainvoke(
                {"run_id": "run-plan", "target": "beats", "chapter_number": 2, "prompt": "Plan Chapter 2"},
                config=cfg_p,
            )
            await plan_g.ainvoke(Command(resume={"approved": True}), config=cfg_p)
            ch2_scenes = kb.list_scenes(chapter_number=2)
            assert len(ch2_scenes) == 2
            sc1, sc2 = ch2_scenes[0], ch2_scenes[1]

            # 3. Draft & accept Scene 1 (verifying refusal fallback + Git commit + rejected minor fact)
            scene_g = build_scene_pipeline_graph(rt)
            cfg_s1 = rt.build_config(thread_id="th-s1", run_id="run-s1", graph_name="scene_pipeline")
            s1_rev = await scene_g.ainvoke(
                {
                    "run_id": "run-s1",
                    "scene_id": sc1.id,
                    "chapter_number": 2,
                    "scene_number": 1,
                    "global_seq": sc1.global_seq,
                    "scene_title": sc1.title,
                    "pov_character_id": sc1.pov_character_id,
                    "rough_draft": sc1.rough_draft,
                    "mode": "quick",
                },
                config=cfg_s1,
            )
            assert any(ev["failure_kind"] == "content_refusal" and ev["will_repack_context"] for ev in fallback_events)
            s1_kb = await scene_g.ainvoke(
                Command(resume={"decision": "accept", "edited_text": s1_rev["draft_text"]}),
                config=cfg_s1,
            )
            facts = s1_kb["__interrupt__"][0].value["candidate_facts"]
            major_id = next(c["id"] for c in facts if c["tier"] == "major")
            minor_id = next(c["id"] for c in facts if c["tier"] == "minor")
            s1_done = await scene_g.ainvoke(
                Command(
                    resume={
                        "approved_fact_ids": [major_id],
                        "rejected_fact_ids": [minor_id],
                        "approved_voice_rules": ["Keep narration grounded in physical texture."],
                    }
                ),
                config=cfg_s1,
            )
            assert s1_done["commit_result"]["git_commit"] is not None

            # 4. Draft & accept Scene 2 -> MUST see Scene 1's guitar + VoiceRule, and suppress rejected "Sleepy"
            seen_prompts.clear()
            cfg_s2 = rt.build_config(thread_id="th-s2", run_id="run-s2", graph_name="scene_pipeline")
            s2_rev = await scene_g.ainvoke(
                {
                    "run_id": "run-s2",
                    "scene_id": sc2.id,
                    "chapter_number": 2,
                    "scene_number": 2,
                    "global_seq": sc2.global_seq,
                    "scene_title": sc2.title,
                    "pov_character_id": sc2.pov_character_id,
                    "rough_draft": sc2.rough_draft,
                    "mode": "quick",
                },
                config=cfg_s2,
            )
            assert any("Rescued Acoustic Guitar" in p for p in seen_prompts)
            assert any("Keep narration grounded in physical texture." in p for p in seen_prompts)
            s2_kb = await scene_g.ainvoke(
                Command(resume={"decision": "accept", "edited_text": s2_rev["draft_text"]}),
                config=cfg_s2,
            )
            # Rejected "Sleepy" fact must NOT be re-proposed!
            assert s2_kb["__interrupt__"][0].value["candidate_facts"] == []
            await scene_g.ainvoke(Command(resume={"approved_fact_ids": []}), config=cfg_s2)

            # 5. Re-edit Scene 1 (retcon guitar) -> flags Scene 2 for continuity check
            cfg_ret = rt.build_config(thread_id="th-ret", run_id="run-ret", graph_name="scene_pipeline")
            await scene_g.ainvoke(
                {
                    "run_id": "run-ret",
                    "scene_id": sc1.id,
                    "chapter_number": 2,
                    "scene_number": 1,
                    "global_seq": sc1.global_seq,
                    "scene_title": sc1.title,
                    "pov_character_id": sc1.pov_character_id,
                    "rough_draft": "RETCONNED scene",
                    "mode": "quick",
                },
                config=cfg_ret,
            )
            ret_kb = await scene_g.ainvoke(
                Command(resume={"decision": "accept", "edited_text": "RETCONNED: Jonah fled empty-handed."}),
                config=cfg_ret,
            )
            retractions = ret_kb["__interrupt__"][0].value["retraction_candidates"]
            assert len(retractions) == 1
            ret_done = await scene_g.ainvoke(
                Command(
                    resume={
                        "approved_fact_ids": [c["id"] for c in ret_kb["__interrupt__"][0].value["candidate_facts"]],
                        "approved_retraction_ids": [retractions[0]["assertion_id"]],
                    }
                ),
                config=cfg_ret,
            )
            assert any(f["target_id"] == sc2.id for f in ret_done["commit_result"]["continuity_flags"])
            assert kb.get_scene(sc2.id).needs_continuity_check is True

            # 6. External Markdown edit triggers sync drift
            md_store.write_text("kb/characters/jonah.md", "# Jonah\n- Seventeen-year-old traveler and musician.\n")
            drifts = md_store.detect_sync_drift(store.get_sync_hashes(project_id))
            assert any(d.rel_path == "kb/characters/jonah.md" and d.status == "modified" for d in drifts)
    finally:
        kb.purge_project_data()
        mgr.drop_project_database(db_name)
        mgr.close()
