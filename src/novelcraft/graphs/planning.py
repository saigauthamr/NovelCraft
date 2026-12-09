"""planning & continue LangGraph workflow (Book Spec, Promise Ledger, Chapter/Scene Beats, Serial Continue)."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from novelcraft.domain.models import Chapter, Promise, Scene, new_id, slugify
from novelcraft.graphs.runtime import GraphRuntime


class PlannedSceneBeat(BaseModel):
    scene_number: int
    title: str
    rough_draft: str
    pov_character: str = ""
    mood_tags: list[str] = Field(default_factory=list)


class PlanningOutput(BaseModel):
    markdown_document: str
    coaching_notes: list[str] = Field(default_factory=list)
    chapter_title: str = ""
    scenes: list[PlannedSceneBeat] = Field(default_factory=list)
    promises: list[dict[str, str]] = Field(default_factory=list)
    continue_options: list[dict[str, str]] = Field(default_factory=list)


class PlanningState(TypedDict, total=False):
    run_id: str
    target: Literal["spec", "promises", "beats", "continue"]
    chapter_number: int
    prompt: str
    plan_owner: Literal["writer", "ai"]
    proposal: dict[str, Any]
    approval: dict[str, Any]
    saved_paths: list[str]


def build_planning_graph(runtime: GraphRuntime) -> Any:
    async def generate_plan(state: PlanningState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "generate_plan"})
        ownership = runtime.md_store.get_ownership()
        target = state["target"]
        stage_map = {
            "spec": "story-plan/spec",
            "promises": "story-plan/spec",
            "beats": "story-plan/beats",
            "continue": "story-continue",
        }
        checks = runtime.craft_registry.format_checks_for_prompt(
            stage_map[target],
            craft_language=ownership.craft_language,
            overrides=runtime.kb.list_deliberate_overrides(),
            max_checks=20,
        )
        promises_ctx = "\n".join(
            f"- {p.code} [{p.status}]: {p.description}" for p in runtime.kb.list_promises()
        )
        chapters_ctx = "\n".join(
            f"- Ch {c.number} ({c.title}): {c.card_summary}" for c in runtime.kb.list_chapters()
        )

        role_instruction = (
            "The WRITER owns planning: DO NOT overwrite their plan; provide concise coaching_notes and craft check feedback."
            if ownership.plan == "writer" and target != "continue"
            else (
                "The AI owns planning: draft the requested planning artifact thoroughly and return structured "
                "scenes/promises/continue_options for writer approval."
            )
        )

        def _build(_budget: int) -> list[Any]:
            return [
                SystemMessage(
                    content=(
                        f"You are NovelCraft's story planner (target={target}). {role_instruction}\n\n"
                        f"{checks}\n\n"
                        f"Existing Chapters:\n{chapters_ctx or '(none)'}\n\n"
                        f"Existing Promises:\n{promises_ctx or '(none)'}"
                    )
                ),
                HumanMessage(content=state.get("prompt", f"Plan {target}")),
            ]

        output, _ = await runtime.router.ainvoke_structured(
            "planner",
            PlanningOutput,
            _build,
            project_id=runtime.project_id,
            node_name=f"planning_{target}",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )
        runtime.emit({"type": "node.end", "node": "generate_plan"})
        return {
            "plan_owner": ownership.plan,
            "proposal": output.model_dump(),
        }

    def _after_generate(state: PlanningState) -> str:
        # When writer owns planning (coaching only), no destructive write gate needed unless user saves manually
        if state.get("plan_owner") == "writer" and state.get("target") != "continue":
            return END
        return "approval_gate"

    async def approval_gate(state: PlanningState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "approval_gate"})
        decision = interrupt(
            {
                "gate": "planning_approval",
                "target": state["target"],
                "proposal": state.get("proposal", {}),
            }
        )
        runtime.emit({"type": "node.end", "node": "approval_gate"})
        return {"approval": decision}

    async def save_plan(state: PlanningState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "save_plan"})
        approval = state.get("approval") or {}
        if not approval.get("approved", True):
            runtime.emit({"type": "node.end", "node": "save_plan", "saved": False})
            return {"saved_paths": []}

        proposal = state.get("proposal", {})
        doc = approval.get("edited_markdown") or proposal.get("markdown_document", "")
        target = state["target"]
        saved: list[str] = []

        if target == "spec" and doc:
            h = runtime.md_store.write_text("work/spec/story-spec.md", doc)
            runtime.store.set_sync_hash(runtime.project_id, "work/spec/story-spec.md", h)
            saved.append("work/spec/story-spec.md")

        if proposal.get("promises"):
            existing = {p.code: p for p in runtime.kb.list_promises()}
            for idx, item in enumerate(proposal["promises"], start=len(existing) + 1):
                code = item.get("code") or f"P{idx:02d}"
                raw_st = item.get("status", "planned").lower()
                status = raw_st if raw_st in ("planned", "planted", "advancing", "paid", "dropped") else "planned"
                runtime.kb.upsert_promise(
                    Promise(
                        project_id=runtime.project_id,
                        code=code,
                        description=item.get("description", ""),
                        planted_in=item.get("planted_in", ""),
                        advances=item.get("advances", ""),
                        payoff=item.get("payoff", ""),
                        status=status,  # type: ignore[arg-type]
                    )
                )
            p_hash = runtime.md_store.write_promise_ledger(runtime.kb.list_promises())
            runtime.store.set_sync_hash(runtime.project_id, "work/spec/promise-ledger.md", p_hash)
            saved.append("work/spec/promise-ledger.md")

        if target == "beats":
            ch_num = state.get("chapter_number") or (len(runtime.kb.list_chapters()) + 1)
            ch_title = proposal.get("chapter_title") or f"Chapter {ch_num}"
            ch_slug = slugify(ch_title)
            runtime.kb.upsert_chapter(
                Chapter(project_id=runtime.project_id, number=ch_num, title=ch_title, slug=ch_slug)
            )
            if doc:
                rel = f"work/beats/{ch_num:03d}-{ch_slug}.md"
                h = runtime.md_store.write_text(rel, doc)
                runtime.store.set_sync_hash(runtime.project_id, rel, h)
                saved.append(rel)

            existing_scenes = runtime.kb.list_scenes()
            next_seq = max((s.global_seq for s in existing_scenes), default=0) + 1
            for beat in proposal.get("scenes", []):
                pov_ent = runtime.kb.get_entity_by_name(beat.get("pov_character", ""), kind="Character") if beat.get("pov_character") else None
                runtime.kb.upsert_scene(
                    Scene(
                        id=new_id("sc"),
                        project_id=runtime.project_id,
                        chapter_number=ch_num,
                        scene_number=int(beat["scene_number"]),
                        global_seq=next_seq,
                        title=beat["title"],
                        pov_character_id=pov_ent.id if pov_ent else None,
                        status="draft",
                        rough_draft=beat.get("rough_draft", ""),
                        mood_tags=list(beat.get("mood_tags") or []),
                    )
                )
                next_seq += 1

        if runtime.git_auto_commit and saved:
            runtime.md_store.git_commit_paths(saved, f"Approve planning update ({target})")

        runtime.emit({"type": "node.end", "node": "save_plan", "saved_paths": saved})
        return {"saved_paths": saved}

    graph = StateGraph(PlanningState)
    graph.add_node("generate_plan", generate_plan)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("save_plan", save_plan)
    graph.add_edge(START, "generate_plan")
    graph.add_conditional_edges("generate_plan", _after_generate, {"approval_gate": "approval_gate", END: END})
    graph.add_edge("approval_gate", "save_plan")
    graph.add_edge("save_plan", END)
    return graph.compile(checkpointer=runtime.checkpointer)
