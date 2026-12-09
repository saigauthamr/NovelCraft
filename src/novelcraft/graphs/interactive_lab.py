"""Conversational interactive_lab LangGraph workflow (develop, worldbuild, cast, voice, steer, learn)."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from novelcraft.domain.models import (
    EntityRecord,
    StyleSample,
    VoiceProfile,
    new_id,
    slugify,
)
from novelcraft.graphs.runtime import GraphRuntime

LabKind = Literal["develop", "worldbuild", "cast", "voice", "steer", "learn"]

LAB_STAGE_MAP: dict[LabKind, str] = {
    "develop": "story-develop",
    "worldbuild": "story-worldbuild",
    "cast": "story-cast",
    "voice": "story-voice",
    "steer": "story-steer",
    "learn": "story-learn",
}


class LabProposal(BaseModel):
    reply: str
    has_artifact: bool = False
    artifact_kind: Literal["none", "spec_note", "world_rule", "character", "voice_profile", "steer_patches"] = "none"
    title: str = ""
    markdown: str = ""
    structured_data: dict[str, Any] = Field(default_factory=dict)
    demo_passages: list[dict[str, str]] = Field(default_factory=list)
    steer_patches: list[dict[str, Any]] = Field(default_factory=list)
    affected_entity_names: list[str] = Field(default_factory=list)


class InteractiveLabState(TypedDict, total=False):
    run_id: str
    lab_kind: LabKind
    messages: list[dict[str, str]]  # [{"role": "user"|"assistant", "content": "..."}]
    proposal: dict[str, Any]
    approval: dict[str, Any]
    applied_result: dict[str, Any]


def build_interactive_lab_graph(runtime: GraphRuntime) -> Any:
    async def run_lab_turn(state: InteractiveLabState) -> dict[str, Any]:
        lab_kind: LabKind = state["lab_kind"]
        runtime.emit({"type": "node.start", "node": f"lab_{lab_kind}"})
        ownership = runtime.md_store.get_ownership()
        checks = runtime.craft_registry.format_checks_for_prompt(
            LAB_STAGE_MAP[lab_kind],
            craft_language=ownership.craft_language,
            overrides=runtime.kb.list_deliberate_overrides(),
            max_checks=18,
        )
        entities_summary = "\n".join(
            f"- {e.name} ({e.kind}): {e.summary}" for e in runtime.kb.list_entities()[:30]
        )

        lab_instructions = {
            "develop": "Grill the premise sharply, surface weak assumptions, and propose settled premise notes when ready.",
            "worldbuild": (
                "Build a structured WorldRule ability table (rule_text, costs, limits, counters) in structured_data "
                "and run an explicit exploit hunt & what-if stress test."
            ),
            "cast": (
                "Build a Character sheet (wants, needs, proactive/relatable/capable scales, flaws/restrictions/limitations, "
                "opposition plan, relationships) in structured_data and markdown."
            ),
            "voice": (
                "Help choose viewpoint, tense, distance, cadence, and tone. Generate 2 original ~300-word demo passages "
                "from the writer's actual story in `demo_passages` and a Voice Sheet in `markdown`."
            ),
            "steer": (
                "Translate the writer's plain-language direction change into numbered `steer_patches` showing exact "
                "change, cost, and affected chapters/scenes, plus `affected_entity_names`."
            ),
            "learn": (
                "Teach ONE craft technique clearly with an example, exceptions, and a short exercise on the writer's "
                "story. STRICTLY READ-ONLY: set has_artifact=false and artifact_kind='none'."
            ),
        }[lab_kind]

        slot = "drafter" if lab_kind == "voice" else "planner"

        def _build(_budget: int) -> list[Any]:
            msgs: list[Any] = [
                SystemMessage(
                    content=(
                        f"You are NovelCraft's `{lab_kind}` lab.\n{lab_instructions}\n\n"
                        f"{checks}\n\nCurrent Story Bible:\n{entities_summary or '(empty)'}"
                    )
                )
            ]
            for m in state.get("messages", []):
                if m.get("role") == "assistant":
                    msgs.append(AIMessage(content=m["content"]))
                else:
                    msgs.append(HumanMessage(content=m["content"]))
            return msgs

        proposal, _ = await runtime.router.ainvoke_structured(
            slot,  # type: ignore[arg-type]
            LabProposal,
            _build,
            project_id=runtime.project_id,
            node_name=f"lab_{lab_kind}",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )

        # Enforce strict read-only contract for 'learn'
        if lab_kind == "learn":
            proposal = proposal.model_copy(update={"has_artifact": False, "artifact_kind": "none"})

        updated_messages = [*state.get("messages", []), {"role": "assistant", "content": proposal.reply}]
        runtime.emit({"type": "node.end", "node": f"lab_{lab_kind}"})
        return {
            "messages": updated_messages,
            "proposal": proposal.model_dump(),
        }

    def _after_turn(state: InteractiveLabState) -> str:
        proposal = state.get("proposal") or {}
        if state["lab_kind"] == "learn" or not proposal.get("has_artifact"):
            return END
        return "lab_approval_gate"

    async def lab_approval_gate(state: InteractiveLabState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "lab_approval_gate"})
        decision = interrupt(
            {
                "gate": "lab_approval",
                "lab_kind": state["lab_kind"],
                "proposal": state.get("proposal", {}),
            }
        )
        runtime.emit({"type": "node.end", "node": "lab_approval_gate"})
        return {"approval": decision}

    async def apply_lab_artifact(state: InteractiveLabState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "apply_lab_artifact"})
        approval = state.get("approval") or {}
        if not approval.get("approved", False):
            runtime.emit({"type": "node.end", "node": "apply_lab_artifact", "applied": False})
            return {"applied_result": {"applied": False}}

        proposal = state.get("proposal") or {}
        kind = proposal.get("artifact_kind", "none")
        title = proposal.get("title") or state["lab_kind"]
        md = approval.get("edited_markdown") or proposal.get("markdown", "")
        sdata = proposal.get("structured_data") or {}
        touched: list[str] = []
        flagged_scenes: list[str] = []

        if kind == "world_rule":
            rel = f"kb/world/{slugify(title)}.md"
            h = runtime.md_store.write_text(rel, md or f"# {title}\n")
            runtime.store.set_sync_hash(runtime.project_id, rel, h)
            touched.append(rel)
            runtime.kb.upsert_entity(
                EntityRecord(
                    id=new_id("rul"),
                    project_id=runtime.project_id,
                    kind="WorldRule",
                    name=title,
                    summary=str(sdata.get("summary") or md[:300]),
                    attributes=sdata,
                    kb_path=rel,
                )
            )
        elif kind == "character":
            rel = f"kb/characters/{slugify(title)}.md"
            h = runtime.md_store.write_text(rel, md or f"# {title}\n")
            runtime.store.set_sync_hash(runtime.project_id, rel, h)
            touched.append(rel)
            existing = runtime.kb.get_entity_by_name(title, kind="Character")
            runtime.kb.upsert_entity(
                EntityRecord(
                    id=existing.id if existing else new_id("chr"),
                    project_id=runtime.project_id,
                    kind="Character",
                    name=title,
                    summary=str(sdata.get("summary") or md[:300]),
                    attributes=sdata,
                    kb_path=rel,
                )
            )
        elif kind == "voice_profile":
            rel = "kb/styles/voice.md"
            h = runtime.md_store.write_text(rel, md or "# Voice Sheet\n")
            runtime.store.set_sync_hash(runtime.project_id, rel, h)
            touched.append(rel)
            vp = VoiceProfile(
                project_id=runtime.project_id,
                pov=str(sdata.get("pov", "close third person")),
                tense=str(sdata.get("tense", "past")),
                distance=str(sdata.get("distance", "deep")),
                cadence=str(sdata.get("cadence", "")),
                tone=str(sdata.get("tone", "")),
                sheet_markdown=md,
            )
            runtime.kb.upsert_voice_profile(vp)
            selected_idx = int(approval.get("selected_demo_index", 0))
            demos = proposal.get("demo_passages") or []
            if 0 <= selected_idx < len(demos):
                demo = demos[selected_idx]
                excerpt = demo.get("excerpt", "")
                if excerpt:
                    sample_rel = f"kb/samples/{slugify(demo.get('title', 'voice-anchor'))}.md"
                    sh = runtime.md_store.write_text(sample_rel, f"# {demo.get('title', 'Voice Anchor')}\n\n{excerpt}\n")
                    runtime.store.set_sync_hash(runtime.project_id, sample_rel, sh)
                    touched.append(sample_rel)
                    vecs = await runtime.router.aembed_texts([excerpt], project_id=runtime.project_id)
                    runtime.kb.upsert_style_sample(
                        StyleSample(
                            project_id=runtime.project_id,
                            title=demo.get("title", "Voice Anchor"),
                            mood_tags=["anchor"],
                            excerpt=excerpt,
                        ),
                        embedding=vecs[0] if vecs else None,
                    )
        elif kind == "steer_patches":
            rel = f"work/brainstorm/steer-{slugify(title)}.md"
            h = runtime.md_store.write_text(rel, md or f"# Steering Patches: {title}\n")
            runtime.store.set_sync_hash(runtime.project_id, rel, h)
            touched.append(rel)
            affected_ids: list[str] = []
            for name in proposal.get("affected_entity_names", []):
                ent = runtime.kb.get_entity_by_name(name)
                if ent:
                    affected_ids.append(ent.id)
            if affected_ids:
                flags = runtime.kb.reconcile_scene_provenance(
                    scene_id="steer",
                    scene_seq=0,
                    retracted_assertion_ids=[],
                    affected_entity_ids=affected_ids,
                    reason=f"Steering patch applied: {title}",
                )
                flagged_scenes = [f.target_id for f in flags if f.target_type == "scene"]
            else:
                # If steering applies broadly, flag accepted scenes mentioned in patches
                for sc in runtime.kb.list_scenes():
                    if sc.status == "accepted":
                        runtime.kb.upsert_scene(sc.model_copy(update={"needs_continuity_check": True}))
                        flagged_scenes.append(sc.id)
        elif kind == "spec_note" and md:
            rel = f"work/brainstorm/{slugify(title)}.md"
            h = runtime.md_store.write_text(rel, md)
            runtime.store.set_sync_hash(runtime.project_id, rel, h)
            touched.append(rel)

        if runtime.git_auto_commit and touched:
            runtime.md_store.git_commit_paths(touched, f"Apply {state['lab_kind']} lab proposal: {title}")

        result = {"applied": True, "touched_paths": touched, "flagged_scenes": flagged_scenes}
        runtime.emit({"type": "node.end", "node": "apply_lab_artifact", "result": result})
        return {"applied_result": result}

    graph = StateGraph(InteractiveLabState)
    graph.add_node("run_lab_turn", run_lab_turn)
    graph.add_node("lab_approval_gate", lab_approval_gate)
    graph.add_node("apply_lab_artifact", apply_lab_artifact)
    graph.add_edge(START, "run_lab_turn")
    graph.add_conditional_edges("run_lab_turn", _after_turn, {"lab_approval_gate": "lab_approval_gate", END: END})
    graph.add_edge("lab_approval_gate", "apply_lab_artifact")
    graph.add_edge("apply_lab_artifact", END)
    return graph.compile(checkpointer=runtime.checkpointer)
