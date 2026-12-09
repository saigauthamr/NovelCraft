"""edit_learning LangGraph workflow: diff delivered vs. writer-edited prose -> Learned Style Rules & Exemplars."""

from __future__ import annotations

from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from novelcraft.craft.diff import diff_delivered_vs_edited
from novelcraft.domain.models import StyleSample, VoiceRule
from novelcraft.graphs.runtime import GraphRuntime


class ProposedRuleItem(BaseModel):
    rule_text: str
    category: str = "prose"
    evidence: str = ""


class EditLearningOutput(BaseModel):
    proposed_rules: list[ProposedRuleItem] = Field(default_factory=list)
    standout_excerpts: list[dict[str, str]] = Field(default_factory=list)


class EditLearningState(TypedDict, total=False):
    run_id: str
    scene_id: str
    edited_text: str
    diff_summary: dict[str, Any]
    proposed_rules: list[dict[str, Any]]
    standout_excerpts: list[dict[str, str]]
    approval: dict[str, Any]
    result: dict[str, Any]


def build_edit_learning_graph(runtime: GraphRuntime) -> Any:
    async def analyze_edits(state: EditLearningState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "analyze_edits"})
        snap = runtime.store.get_delivered_snapshot(runtime.project_id, state["scene_id"])
        if snap is None:
            runtime.emit({"type": "node.end", "node": "analyze_edits", "no_snapshot": True})
            return {"diff_summary": {"changed": False}, "proposed_rules": [], "standout_excerpts": []}

        delivered = snap["delivered_text"]
        edited = state.get("edited_text", "")
        diff = diff_delivered_vs_edited(delivered, edited)
        diff_dict = {
            "changed": diff.changed,
            "similarity_ratio": diff.similarity_ratio,
            "total_word_delta": diff.total_word_delta,
            "counts_by_kind": diff.counts_by_kind,
            "hunk_count": len(diff.hunks),
        }
        if not diff.changed:
            runtime.emit({"type": "node.end", "node": "analyze_edits", "unchanged": True})
            return {"diff_summary": diff_dict, "proposed_rules": [], "standout_excerpts": []}

        hunks_txt = "\n\n".join(
            f"[{h.kind.upper()} delta={h.word_delta:+d}]\nBEFORE: {h.before}\nAFTER: {h.after}"
            for h in diff.hunks[:15]
        )

        def _build(_budget: int) -> list[Any]:
            return [
                SystemMessage(
                    content=(
                        "Compare the AI-delivered draft against the writer's edits. Propose concise one-line "
                        "Learned Style Rules ONLY where clear editing patterns emerge, and optionally flag "
                        "1-2 standout writer-edited paragraphs as candidate Style Exemplars."
                    )
                ),
                HumanMessage(content=hunks_txt),
            ]

        output, _ = await runtime.router.ainvoke_structured(
            "extractor",
            EditLearningOutput,
            _build,
            project_id=runtime.project_id,
            node_name="edit_learning_analyze",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )

        # Suppress previously rejected rules
        existing_voice = runtime.kb.get_voice_profile()
        rejected = {r.rule_text.lower().strip() for r in existing_voice.rules if r.status == "rejected"}
        filtered_rules = [
            r.model_dump() for r in output.proposed_rules if r.rule_text.lower().strip() not in rejected
        ]

        runtime.emit({"type": "node.end", "node": "analyze_edits"})
        return {
            "diff_summary": diff_dict,
            "proposed_rules": filtered_rules,
            "standout_excerpts": output.standout_excerpts,
        }

    def _after_analyze(state: EditLearningState) -> str:
        if not state.get("proposed_rules") and not state.get("standout_excerpts"):
            return "cleanup_snapshot"
        return "edit_learning_gate"

    async def edit_learning_gate(state: EditLearningState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "edit_learning_gate"})
        decision = interrupt(
            {
                "gate": "edit_learning_approval",
                "scene_id": state["scene_id"],
                "diff_summary": state.get("diff_summary", {}),
                "proposed_rules": state.get("proposed_rules", []),
                "standout_excerpts": state.get("standout_excerpts", []),
            }
        )
        runtime.emit({"type": "node.end", "node": "edit_learning_gate"})
        return {"approval": decision}

    async def commit_lessons(state: EditLearningState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "commit_lessons"})
        approval = state.get("approval") or {}
        approved_texts = set(approval.get("approved_rules", []))
        rejected_texts = set(approval.get("rejected_rules", []))
        starred_excerpts = list(approval.get("starred_excerpts", []))

        confirmed_count = 0
        for item in state.get("proposed_rules", []):
            txt = item["rule_text"]
            if txt in approved_texts:
                runtime.kb.upsert_voice_rule(
                    VoiceRule(
                        project_id=runtime.project_id,
                        rule_text=txt,
                        category=item.get("category", "prose"),
                        status="confirmed",
                        source_scene_ids=[state["scene_id"]],
                    )
                )
                confirmed_count += 1
            elif txt in rejected_texts:
                runtime.kb.upsert_voice_rule(
                    VoiceRule(
                        project_id=runtime.project_id,
                        rule_text=txt,
                        category=item.get("category", "prose"),
                        status="rejected",
                        source_scene_ids=[state["scene_id"]],
                    )
                )

        # Append confirmed rules into kb/styles/voice.md
        if confirmed_count > 0:
            existing_md = runtime.md_store.read_text("kb/styles/voice.md") if runtime.md_store.exists("kb/styles/voice.md") else "# Voice Sheet\n"
            additions = "\n".join(f"- {t}" for t in sorted(approved_texts))
            updated_md = f"{existing_md.rstrip()}\n\n## Learned Style Rules\n{additions}\n"
            h = runtime.md_store.write_text("kb/styles/voice.md", updated_md)
            runtime.store.set_sync_hash(runtime.project_id, "kb/styles/voice.md", h)

        starred_count = 0
        for ex in starred_excerpts:
            excerpt = ex.get("excerpt", "").strip()
            if not excerpt:
                continue
            vecs = await runtime.router.aembed_texts([excerpt], project_id=runtime.project_id)
            runtime.kb.upsert_style_sample(
                StyleSample(
                    project_id=runtime.project_id,
                    title=ex.get("title", "Edited Scene Exemplar"),
                    mood_tags=list(ex.get("mood_tags") or ["edited"]),
                    excerpt=excerpt,
                    source_scene_id=state["scene_id"],
                ),
                embedding=vecs[0] if vecs else None,
            )
            starred_count += 1

        runtime.store.delete_delivered_snapshot(runtime.project_id, state["scene_id"])
        res = {
            "confirmed_rules": confirmed_count,
            "rejected_rules": len(rejected_texts),
            "starred_exemplars": starred_count,
        }
        runtime.emit({"type": "node.end", "node": "commit_lessons", "result": res})
        return {"result": res}

    async def cleanup_snapshot(state: EditLearningState) -> dict[str, Any]:
        runtime.store.delete_delivered_snapshot(runtime.project_id, state["scene_id"])
        return {"result": {"confirmed_rules": 0, "rejected_rules": 0, "starred_exemplars": 0}}

    graph = StateGraph(EditLearningState)
    graph.add_node("analyze_edits", analyze_edits)
    graph.add_node("edit_learning_gate", edit_learning_gate)
    graph.add_node("commit_lessons", commit_lessons)
    graph.add_node("cleanup_snapshot", cleanup_snapshot)
    graph.add_edge(START, "analyze_edits")
    graph.add_conditional_edges(
        "analyze_edits",
        _after_analyze,
        {"edit_learning_gate": "edit_learning_gate", "cleanup_snapshot": "cleanup_snapshot"},
    )
    graph.add_edge("edit_learning_gate", "commit_lessons")
    graph.add_edge("commit_lessons", END)
    graph.add_edge("cleanup_snapshot", END)
    return graph.compile(checkpointer=runtime.checkpointer)
