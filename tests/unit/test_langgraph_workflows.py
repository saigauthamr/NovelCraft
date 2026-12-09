"""Unit tests for Issues 07–10: All 6 specialist LangGraph workflows with mocked LLMs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from novelcraft.context import ContextPacker
from novelcraft.craft import CraftRegistry
from novelcraft.domain import EntityRecord, ModelTarget, OwnershipPreset, Scene
from novelcraft.graphs import (
    GraphRuntime,
    build_adopt_sync_graph,
    build_chapter_review_graph,
    build_edit_learning_graph,
    build_interactive_lab_graph,
    build_planning_graph,
    build_scene_pipeline_graph,
)
from novelcraft.kb import InMemoryKnowledgeBase
from novelcraft.llm import ModelRouter, ProviderConfig
from novelcraft.storage.markdown import MarkdownProjectStore
from novelcraft.storage.sqlite import OperationalStore


@dataclass
class _FakeResp:
    content: str
    response_metadata: dict[str, Any]
    usage_metadata: dict[str, Any]


class _ScriptedChatModel:
    def __init__(self, handler: Any) -> None:
        self.handler = handler

    async def ainvoke(self, messages: list[Any], config: Any = None) -> _FakeResp:
        full_prompt = "\n".join(str(getattr(m, "content", m)) for m in messages)
        return _FakeResp(content=self.handler(full_prompt), response_metadata={"finish_reason": "stop"}, usage_metadata={})


def _make_runtime(
    tmp_path: Path,
    handler: Any,
    *,
    checkpointer: Any = None,
    auto_approve_minor: bool = False,
) -> GraphRuntime:
    md_store = MarkdownProjectStore(tmp_path / "story")
    md_store.scaffold("Harbor Story", OwnershipPreset(plan="ai", draft="ai", revise="ai"))
    store = OperationalStore(tmp_path / "novelcraft.db")
    kb = InMemoryKnowledgeBase("proj-1")
    providers = {"fake": ProviderConfig(id="fake", name="Fake", kind="openai_compat", base_url="http://fake")}
    target = [ModelTarget(provider_id="fake", model_id="fake-1", context_window=64_000)]
    slots = {
        (None, slot, None): target
        for slot in ("planner", "drafter", "critic", "reviser", "extractor")
    }
    router = ModelRouter(
        providers=providers,
        slots=slots,
        store=store,
        chat_model_factory=lambda _p, _t: _ScriptedChatModel(handler),
    )
    reg = CraftRegistry.load_default()
    packer = ContextPacker(kb=kb, md_store=md_store, craft_registry=reg)
    return GraphRuntime(
        project_id="proj-1",
        kb=kb,
        md_store=md_store,
        store=store,
        router=router,
        craft_registry=reg,
        packer=packer,
        checkpointer=checkpointer or MemorySaver(),
        auto_approve_minor=auto_approve_minor,
    )


async def test_scene_pipeline_full_loop_with_sqlite_checkpointer_and_retcon(tmp_path: Path) -> None:
    critique_calls = {"n": 0}

    def scripted(prompt: str) -> str:
        if "SceneBrief" in prompt:
            return json.dumps(
                {
                    "pov_character": "Mara",
                    "want": "Hide the compass before customs arrives",
                    "dread": "Being caught smuggling",
                    "blind_spot": "The harbor watch already suspects pier seven",
                    "sensory_focus": "Wet hemp rope and diesel fumes",
                    "word_budget": 900,
                    "promises_touched": ["P01"],
                    "mood_tags": ["tense"],
                }
            )
        if "Audit this drafted scene" in prompt:
            critique_calls["n"] += 1
            if critique_calls["n"] == 1:
                return json.dumps(
                    {
                        "alive_elements": ["Wet hemp rope detail"],
                        "findings": [
                            {"category": "prose", "severity": "major", "message": "Ending feels rushed."}
                        ],
                    }
                )
            return json.dumps({"alive_elements": ["Wet hemp rope detail"], "findings": []})
        if "Revise the scene prose" in prompt:
            return "Wet hemp rope bit into Mara's palms as she tucked the brass compass beneath the loose plank."
        if "Extract structured Story Bible" in prompt:
            if "retconned" in prompt.lower():
                return json.dumps(
                    {
                        "scene_summary": "Mara leaves empty-handed before customs arrives.",
                        "candidate_facts": [
                            {
                                "tier": "major",
                                "entity_kind": "StateAssertion",
                                "subject_name": "Mara",
                                "predicate": "LOCATION",
                                "value": "Pier Seven",
                                "summary": "Mara is at Pier Seven.",
                            }
                        ],
                        "proposed_voice_rules": [],
                    }
                )
            return json.dumps(
                {
                    "scene_summary": "Mara hides the brass compass at Pier Seven.",
                    "candidate_facts": [
                        {
                            "tier": "major",
                            "entity_kind": "StateAssertion",
                            "subject_name": "Mara",
                            "predicate": "POSSESSES",
                            "value": "Brass Compass",
                            "summary": "Mara possesses the brass compass.",
                        },
                        {
                            "tier": "minor",
                            "entity_kind": "StateAssertion",
                            "subject_name": "Mara",
                            "predicate": "MOOD",
                            "value": "Nervous",
                            "summary": "Mara is nervous.",
                        },
                    ],
                    "proposed_voice_rules": ["Prefer tactile maritime verbs."],
                }
            )
        return "Mara hurried along the pier clutching the brass compass."

    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "checkpoints.db")) as saver:
        rt = _make_runtime(tmp_path, scripted, checkpointer=saver)
        mara = rt.kb.upsert_entity(
            EntityRecord(id="char_mara", project_id="proj-1", kind="Character", name="Mara", summary="Captain")
        )
        graph = build_scene_pipeline_graph(rt)
        cfg = rt.build_config(thread_id="th-sc1", run_id="run-sc1", graph_name="scene_pipeline")

        # Start run -> should auto-revise once and pause at human_review_gate
        out1 = await graph.ainvoke(
            {
                "run_id": "run-sc1",
                "scene_id": "sc_1",
                "chapter_number": 1,
                "scene_number": 1,
                "global_seq": 1,
                "scene_title": "Pier Seven",
                "pov_character_id": mara.id,
                "rough_draft": "Mara hides the brass compass at Pier Seven.",
                "mode": "full",
            },
            config=cfg,
        )
        assert "__interrupt__" in out1
        assert out1["__interrupt__"][0].value["gate"] == "human_review"
        assert critique_calls["n"] == 2  # initial critique + post-auto_revise re-critique

        # Resume #1: Accept prose -> pauses at kb_approval gate
        out2 = await graph.ainvoke(
            Command(resume={"decision": "accept", "edited_text": out1["draft_text"]}),
            config=cfg,
        )
        assert "__interrupt__" in out2
        kb_gate = out2["__interrupt__"][0].value
        assert kb_gate["gate"] == "kb_approval"
        assert len(kb_gate["candidate_facts"]) == 2
        major_id = next(c["id"] for c in kb_gate["candidate_facts"] if c["tier"] == "major")
        minor_id = next(c["id"] for c in kb_gate["candidate_facts"] if c["tier"] == "minor")

        # Resume #2: Approve major fact, reject minor fact, approve voice rule -> commits
        out3 = await graph.ainvoke(
            Command(
                resume={
                    "approved_fact_ids": [major_id],
                    "rejected_fact_ids": [minor_id],
                    "approved_voice_rules": ["Prefer tactile maritime verbs."],
                }
            ),
            config=cfg,
        )
        assert out3["commit_result"]["committed_facts"] == 1
        assert out3["commit_result"]["rejected_facts"] == 1
        assert rt.md_store.exists(out3["commit_result"]["scene_path"])
        assert len(rt.kb.list_rejected_fingerprints()) == 1
        assert any(r.rule_text == "Prefer tactile maritime verbs." and r.status == "confirmed" for r in rt.kb.get_voice_profile().rules)

        # Add Scene 2 referencing Mara, then retcon Scene 1 to verify retraction & downstream flag
        rt.kb.upsert_scene(
            Scene(
                id="sc_2",
                project_id="proj-1",
                chapter_number=1,
                scene_number=2,
                global_seq=2,
                title="Customs Gate",
                pov_character_id=mara.id,
                status="accepted",
            ),
            featured_entity_ids=[mara.id],
        )
        cfg_retcon = rt.build_config(thread_id="th-sc1-retcon", run_id="run-sc1-retcon", graph_name="scene_pipeline")
        await graph.ainvoke(
            {
                "run_id": "run-sc1-retcon",
                "scene_id": "sc_1",
                "chapter_number": 1,
                "scene_number": 1,
                "global_seq": 1,
                "scene_title": "Pier Seven",
                "pov_character_id": mara.id,
                "rough_draft": "Retconned scene without the compass.",
                "mode": "quick",
            },
            config=cfg_retcon,
        )
        r2 = await graph.ainvoke(
            Command(resume={"decision": "accept", "edited_text": "Retconned: Mara left Pier Seven empty-handed."}),
            config=cfg_retcon,
        )
        ret_gate = r2["__interrupt__"][0].value
        assert len(ret_gate["retraction_candidates"]) == 1
        retract_id = ret_gate["retraction_candidates"][0]["assertion_id"]

        r3 = await graph.ainvoke(
            Command(
                resume={
                    "approved_fact_ids": [c["id"] for c in ret_gate["candidate_facts"]],
                    "approved_retraction_ids": [retract_id],
                }
            ),
            config=cfg_retcon,
        )
        assert r3["commit_result"]["retracted_assertions"] == 1
        assert any(f["target_id"] == "sc_2" for f in r3["commit_result"]["continuity_flags"])
        assert rt.kb.get_scene("sc_2").needs_continuity_check is True


async def test_chapter_review_and_planning_graphs(tmp_path: Path) -> None:
    def scripted(prompt: str) -> str:
        if "Review this assembled chapter" in prompt:
            return json.dumps(
                {
                    "summary": "Mara clears the docks and sets sail.",
                    "characters_present": ["Mara"],
                    "promises_moved": ["P01"],
                    "open_hooks": ["Harbor watch spotted her wake."],
                    "findings": [],
                }
            )
        return json.dumps(
            {
                "markdown_document": "# Chapter 1 Beats\n\n1. Dockside\n",
                "coaching_notes": ["Strong opening hook."],
                "chapter_title": "Harbor Fog",
                "scenes": [
                    {"scene_number": 1, "title": "Dockside", "rough_draft": "Mara checks the pier.", "pov_character": "Mara"}
                ],
                "promises": [
                    {"code": "P01", "description": "Missing ledger", "planted_in": "Ch 1", "status": "planted"}
                ],
                "continue_options": [],
            }
        )

    rt = _make_runtime(tmp_path, scripted)
    plan_graph = build_planning_graph(rt)
    cfg_p = rt.build_config(thread_id="th-plan", run_id="run-plan", graph_name="planning")
    p1 = await plan_graph.ainvoke({"run_id": "run-plan", "target": "beats", "chapter_number": 1, "prompt": "Plan Ch 1"}, config=cfg_p)
    assert "__interrupt__" in p1
    p2 = await plan_graph.ainvoke(Command(resume={"approved": True}), config=cfg_p)
    assert any("work/beats/" in p for p in p2["saved_paths"])
    assert len(rt.kb.list_scenes(chapter_number=1)) == 1

    # Add prose to the planned scene and run chapter_review
    sc = rt.kb.list_scenes(chapter_number=1)[0]
    rt.kb.upsert_scene(sc.model_copy(update={"prose": "Fog drifted over Pier Seven.", "status": "accepted"}))
    rev_graph = build_chapter_review_graph(rt)
    cfg_r = rt.build_config(thread_id="th-rev", run_id="run-rev", graph_name="chapter_review")
    rev_out = await rev_graph.ainvoke({"run_id": "run-rev", "chapter_number": 1}, config=cfg_r)
    assert rt.md_store.exists(rev_out["assembled_path"])
    assert rt.md_store.exists(rev_out["card_path"])
    assert rt.kb.list_chapters()[0].card_summary == "Mara clears the docks and sets sail."


async def test_interactive_lab_learn_readonly_and_steer_flags(tmp_path: Path) -> None:
    def scripted(prompt: str) -> str:
        if "`learn`" in prompt:
            return json.dumps(
                {
                    "reply": "Here is how Promise, Progress, Payoff works with an exercise.",
                    "has_artifact": True,  # Graph MUST strip this for learn mode
                    "artifact_kind": "spec_note",
                    "markdown": "Should never be written",
                }
            )
        return json.dumps(
            {
                "reply": "Proposed steering patches to make Mara colder.",
                "has_artifact": True,
                "artifact_kind": "steer_patches",
                "title": "Colder Mara",
                "markdown": "# Steering: Colder Mara\n1. Trim warmth in Ch 1.",
                "steer_patches": [{"id": 1, "change": "Make Mara colder", "cost": "Re-check Ch 1"}],
                "affected_entity_names": ["Mara"],
            }
        )

    rt = _make_runtime(tmp_path, scripted)
    mara = rt.kb.upsert_entity(EntityRecord(id="char_mara", project_id="proj-1", kind="Character", name="Mara", summary="Captain"))
    rt.kb.upsert_scene(
        Scene(
            id="sc_1",
            project_id="proj-1",
            chapter_number=1,
            scene_number=1,
            global_seq=1,
            title="Pier Seven",
            pov_character_id=mara.id,
            status="accepted",
        ),
        featured_entity_ids=[mara.id],
    )
    lab_graph = build_interactive_lab_graph(rt)

    # 1. Learn mode must never interrupt or write files
    cfg_l = rt.build_config(thread_id="th-learn", run_id="run-learn", graph_name="interactive_lab")
    out_l = await lab_graph.ainvoke(
        {"run_id": "run-learn", "lab_kind": "learn", "messages": [{"role": "user", "content": "Teach me promises"}]},
        config=cfg_l,
    )
    assert "__interrupt__" not in out_l
    assert out_l["proposal"]["has_artifact"] is False

    # 2. Steer mode interrupts and flags Mara's scene on approval
    cfg_s = rt.build_config(thread_id="th-steer", run_id="run-steer", graph_name="interactive_lab")
    out_s1 = await lab_graph.ainvoke(
        {"run_id": "run-steer", "lab_kind": "steer", "messages": [{"role": "user", "content": "Make Mara colder"}]},
        config=cfg_s,
    )
    assert "__interrupt__" in out_s1
    out_s2 = await lab_graph.ainvoke(Command(resume={"approved": True}), config=cfg_s)
    assert "sc_1" in out_s2["applied_result"]["flagged_scenes"]
    assert rt.kb.get_scene("sc_1").needs_continuity_check is True


async def test_adopt_sync_and_edit_learning_graphs(tmp_path: Path) -> None:
    def scripted(prompt: str) -> str:
        if "Compare the AI-delivered draft" in prompt:
            return json.dumps(
                {
                    "proposed_rules": [
                        {"rule_text": "Cut opening weather clichés.", "category": "prose"},
                        {"rule_text": "Use shorter dialogue tags.", "category": "dialogue"},
                    ],
                    "standout_excerpts": [
                        {"title": "Sharp Harbor Line", "excerpt": "The tide stank of rust and old kelp."}
                    ],
                }
            )
        return json.dumps(
            {
                "entities": [
                    {"kind": "Character", "name": "Jonah", "aliases": ["JoJo"], "summary": "Seventeen-year-old traveler."}
                ],
                "voice_summary": "Grounded dry humor",
            }
        )

    rt = _make_runtime(tmp_path, scripted)
    # Seed an existing chapter & character file in the folder
    rt.md_store.write_text("kb/characters/jonah.md", "# Jonah\nTraveler.\n")
    rt.md_store.write_text("work/drafts/chapter-1-boats.md", "# Chapter 1\nBoats in the fog.\n")

    adopt_graph = build_adopt_sync_graph(rt)
    cfg_a = rt.build_config(thread_id="th-adopt", run_id="run-adopt", graph_name="adopt_sync")
    a1 = await adopt_graph.ainvoke({"run_id": "run-adopt", "mode": "adopt"}, config=cfg_a)
    assert "__interrupt__" in a1
    a2 = await adopt_graph.ainvoke(Command(resume={"approved": True}), config=cfg_a)
    assert a2["commit_summary"]["entities_committed"] == 1
    assert a2["commit_summary"]["scenes_imported"] == 1
    assert rt.md_store.exists("work/adopt/provenance.md")

    # External edit sync should detect only modified files
    rt.md_store.write_text("kb/characters/jonah.md", "# Jonah\nTraveler and guitarist.\n")
    cfg_sync = rt.build_config(thread_id="th-sync", run_id="run-sync", graph_name="adopt_sync")
    s1 = await adopt_graph.ainvoke({"run_id": "run-sync", "mode": "sync"}, config=cfg_sync)
    assert s1["__interrupt__"][0].value["drifted_files"][0]["rel_path"] == "kb/characters/jonah.md"
    await adopt_graph.ainvoke(Command(resume={"approved": True}), config=cfg_sync)

    # Edit learning graph
    rt.store.save_delivered_snapshot(
        project_id="proj-1",
        scene_id="sc_edit",
        chapter_number=1,
        scene_number=1,
        delivered_text="It was a dark and stormy morning at the harbor.\n\nHe said hello loudly.",
        delivered_hash="oldhash",
    )
    el_graph = build_edit_learning_graph(rt)
    cfg_el = rt.build_config(thread_id="th-el", run_id="run-el", graph_name="edit_learning")
    el1 = await el_graph.ainvoke(
        {
            "run_id": "run-el",
            "scene_id": "sc_edit",
            "edited_text": "The tide stank of rust and old kelp.\n\n'Hello,' he said.",
        },
        config=cfg_el,
    )
    assert "__interrupt__" in el1
    el2 = await el_graph.ainvoke(
        Command(
            resume={
                "approved_rules": ["Cut opening weather clichés."],
                "rejected_rules": ["Use shorter dialogue tags."],
                "starred_excerpts": el1["__interrupt__"][0].value["standout_excerpts"],
            }
        ),
        config=cfg_el,
    )
    assert el2["result"]["confirmed_rules"] == 1
    assert el2["result"]["rejected_rules"] == 1
    assert el2["result"]["starred_exemplars"] == 1
    assert rt.store.get_delivered_snapshot("proj-1", "sc_edit") is None
