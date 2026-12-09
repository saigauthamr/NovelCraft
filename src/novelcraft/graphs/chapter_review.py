"""chapter_review LangGraph workflow: assemble Scenes -> chapter checks -> rebuild Chapter Card."""

from __future__ import annotations

from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from novelcraft.craft.cards import build_chapter_card_markdown
from novelcraft.craft.check_text import run_text_checks
from novelcraft.craft.habits import analyze_prose_habits
from novelcraft.domain.models import Chapter, ChapterCard, Finding, sha256_text, slugify
from novelcraft.graphs.runtime import GraphRuntime


class ChapterReviewOutput(BaseModel):
    summary: str
    characters_present: list[str] = Field(default_factory=list)
    promises_moved: list[str] = Field(default_factory=list)
    open_hooks: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class ChapterReviewState(TypedDict, total=False):
    run_id: str
    chapter_number: int
    chapter_title: str
    assembled_path: str
    assembled_text: str
    content_hash: str
    deterministic_findings: list[dict[str, Any]]
    review_findings: list[dict[str, Any]]
    card_path: str
    report_path: str
    card_summary: str


def build_chapter_review_graph(runtime: GraphRuntime) -> Any:
    async def assemble_chapter(state: ChapterReviewState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "assemble_chapter"})
        ch_num = state["chapter_number"]
        existing_ch = next((c for c in runtime.kb.list_chapters() if c.number == ch_num), None)
        title = state.get("chapter_title") or (existing_ch.title if existing_ch else f"Chapter {ch_num}")
        chapter = Chapter(
            id=existing_ch.id if existing_ch else f"ch_{ch_num}",
            project_id=runtime.project_id,
            number=ch_num,
            title=title,
            slug=slugify(title),
        )
        scenes = runtime.kb.list_scenes(chapter_number=ch_num)
        # Hydrate scene prose from disk when stored on disk
        hydrated = []
        for sc in scenes:
            rel = runtime.md_store.scene_rel_path(sc.chapter_number, sc.scene_number, sc.title)
            prose = sc.prose
            if not prose and runtime.md_store.exists(rel):
                prose = runtime.md_store.read_text(rel)
            hydrated.append(sc.model_copy(update={"prose": prose}))

        rel_path, digest = runtime.md_store.assemble_chapter(chapter, hydrated)
        assembled_text = runtime.md_store.read_text(rel_path)
        runtime.store.set_sync_hash(runtime.project_id, rel_path, digest)
        runtime.emit({"type": "node.end", "node": "assemble_chapter", "path": rel_path})
        return {
            "chapter_title": title,
            "assembled_path": rel_path,
            "assembled_text": assembled_text,
            "content_hash": digest,
        }

    async def review_and_build_card(state: ChapterReviewState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "review_and_build_card"})
        text = state.get("assembled_text", "")
        habits = analyze_prose_habits(text)
        _, avoided = runtime.md_store.read_vocab()
        text_findings = run_text_checks(text, avoided_terms=avoided)
        det_findings = [f.model_dump() for f in [*habits.findings, *text_findings]]

        checks_prompt = runtime.craft_registry.format_checks_for_prompt(
            "story-check",
            overrides=runtime.kb.list_deliberate_overrides(),
            max_checks=20,
        )

        def _build(_budget: int) -> list[Any]:
            return [
                SystemMessage(
                    content=(
                        "Review this assembled chapter for scene-to-scene pacing, arc momentum, "
                        "Promise advancement, and continuity. Also produce a concise Chapter Card summary.\n\n"
                        + checks_prompt
                    )
                ),
                HumanMessage(content=text[:24_000]),
            ]

        review, _ = await runtime.router.ainvoke_structured(
            "critic",
            ChapterReviewOutput,
            _build,
            project_id=runtime.project_id,
            node_name="chapter_review",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )

        ch_num = state["chapter_number"]
        title = state["chapter_title"]
        card = ChapterCard(
            chapter_number=ch_num,
            title=title,
            source_hash=state.get("content_hash") or sha256_text(text),
            summary=review.summary,
            characters_present=review.characters_present,
            promises_moved=review.promises_moved,
            open_hooks=review.open_hooks,
        )
        card_md = build_chapter_card_markdown(card)
        card_rel = f"work/cards/{ch_num:03d}-{slugify(title)}.md"
        card_hash = runtime.md_store.write_text(card_rel, card_md)
        runtime.store.set_sync_hash(runtime.project_id, card_rel, card_hash)

        all_findings = [*det_findings, *[f.model_dump() for f in review.findings]]
        report_lines = [f"# Critique Report · Chapter {ch_num}: {title}", ""]
        if not all_findings:
            report_lines.append("No open findings.")
        else:
            for f in all_findings:
                report_lines.append(f"- [open] ({f.get('severity')}) {f.get('message')}")
        report_rel = f"work/critique-reports/{ch_num:03d}-{slugify(title)}.md"
        report_hash = runtime.md_store.write_text(report_rel, "\n".join(report_lines) + "\n")
        runtime.store.set_sync_hash(runtime.project_id, report_rel, report_hash)

        # Update Chapter node in Neo4j
        existing = next((c for c in runtime.kb.list_chapters() if c.number == ch_num), None)
        runtime.kb.upsert_chapter(
            Chapter(
                id=existing.id if existing else f"ch_{ch_num}",
                project_id=runtime.project_id,
                number=ch_num,
                title=title,
                slug=slugify(title),
                status="reviewed",
                card_summary=review.summary,
                content_hash=state.get("content_hash", ""),
                needs_continuity_check=False,
            )
        )

        if runtime.git_auto_commit:
            runtime.md_store.git_commit_paths(
                [state["assembled_path"], card_rel, report_rel],
                f"Review & assemble Chapter {ch_num}: {title}",
            )

        runtime.emit({"type": "node.end", "node": "review_and_build_card", "card_path": card_rel})
        return {
            "deterministic_findings": det_findings,
            "review_findings": all_findings,
            "card_path": card_rel,
            "report_path": report_rel,
            "card_summary": review.summary,
        }

    graph = StateGraph(ChapterReviewState)
    graph.add_node("assemble_chapter", assemble_chapter)
    graph.add_node("review_and_build_card", review_and_build_card)
    graph.add_edge(START, "assemble_chapter")
    graph.add_edge("assemble_chapter", "review_and_build_card")
    graph.add_edge("review_and_build_card", END)
    return graph.compile(checkpointer=runtime.checkpointer)
