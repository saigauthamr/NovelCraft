"""adopt_sync LangGraph workflow: import existing story repos & reconcile external Markdown edits."""

from __future__ import annotations

import re
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from novelcraft.craft.adopt import scan_existing_project, write_provenance
from novelcraft.domain.models import (
    Chapter,
    EntityRecord,
    Scene,
    VoiceProfile,
    new_id,
    sha256_text,
    slugify,
)
from novelcraft.graphs.runtime import GraphRuntime


class AdoptEntityProposal(BaseModel):
    kind: Literal["Character", "Location", "Faction", "Item", "WorldRule", "Event"] = "Character"
    name: str
    aliases: list[str] = Field(default_factory=list)
    summary: str
    kb_path: str | None = None


class AdoptRelationshipProposal(BaseModel):
    from_name: str
    to_name: str
    rel_type: str
    summary: str = ""


class AdoptExtractionOutput(BaseModel):
    entities: list[AdoptEntityProposal] = Field(default_factory=list)
    relationships: list[AdoptRelationshipProposal] = Field(default_factory=list)
    voice_summary: str = ""


class AdoptSyncState(TypedDict, total=False):
    run_id: str
    mode: Literal["adopt", "sync"]
    scanned_files: list[str]
    drifted_files: list[dict[str, Any]]
    proposed_entities: list[dict[str, Any]]
    proposed_relationships: list[dict[str, Any]]
    proposed_scenes: list[dict[str, Any]]
    voice_summary: str
    approval: dict[str, Any]
    commit_summary: dict[str, Any]


def _extract_chapter_number(rel_path: str) -> int | None:
    m = re.search(r"(?:chapter[-_\s]*|/)(\d{1,3})\b", rel_path.lower())
    return int(m.group(1)) if m else None


def build_adopt_sync_graph(runtime: GraphRuntime) -> Any:
    async def scan_and_extract(state: AdoptSyncState) -> dict[str, Any]:
        mode = state.get("mode", "sync")
        runtime.emit({"type": "node.start", "node": f"adopt_sync_scan_{mode}"})

        docs_to_process: list[tuple[str, str, str]] = []  # (rel_path, category, text)
        drifted_payload: list[dict[str, Any]] = []
        proposed_scenes: list[dict[str, Any]] = []

        if mode == "adopt":
            scan = scan_existing_project(runtime.md_store.root_path)
            write_provenance(runtime.md_store.root_path, scan)
            for doc in scan.documents:
                if doc.rel_path == "work/adopt/provenance.md":
                    continue
                docs_to_process.append((doc.rel_path, doc.category, doc.text))
                if doc.category == "draft":
                    ch_num = _extract_chapter_number(doc.rel_path) or (len(proposed_scenes) + 1)
                    title = doc.rel_path.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("-", " ").title()
                    proposed_scenes.append(
                        {
                            "rel_path": doc.rel_path,
                            "chapter_number": ch_num,
                            "scene_number": 1,
                            "title": title,
                            "word_count": len(doc.text.split()),
                            "content_hash": sha256_text(doc.text),
                        }
                    )
        else:
            recorded = runtime.store.get_sync_hashes(runtime.project_id)
            drifts = runtime.md_store.detect_sync_drift(recorded)
            for d in drifts:
                drifted_payload.append(
                    {"rel_path": d.rel_path, "status": d.status, "current_hash": d.current_hash}
                )
                if d.status in ("added", "modified") and runtime.md_store.exists(d.rel_path):
                    cat = "kb" if d.rel_path.startswith("kb/") else "work"
                    docs_to_process.append((d.rel_path, cat, runtime.md_store.read_text(d.rel_path)))

        if not docs_to_process:
            runtime.emit({"type": "node.end", "node": f"adopt_sync_scan_{mode}", "empty": True})
            return {
                "scanned_files": [],
                "drifted_files": drifted_payload,
                "proposed_entities": [],
                "proposed_scenes": [],
                "voice_summary": "",
            }

        excerpt_bundle = "\n\n---\n\n".join(
            f"FILE: {rel} ({cat})\n{txt[:2500]}" for rel, cat, txt in docs_to_process[:25]
        )

        def _build(_budget: int) -> list[Any]:
            return [
                SystemMessage(
                    content=(
                        "Extract Story Bible entities (Character, Location, Faction, Item, WorldRule, Event), "
                        "key relationships between them (from_name, to_name, rel_type, summary), "
                        "and a brief voice_summary from these project documents. Include `kb_path` when the entity "
                        "comes from a kb/ file. Keep to the 12-18 most important entities and 10-15 relationships."
                    )
                ),
                HumanMessage(content=excerpt_bundle),
            ]

        extracted, _ = await runtime.router.ainvoke_structured(
            "extractor",
            AdoptExtractionOutput,
            _build,
            project_id=runtime.project_id,
            node_name=f"adopt_sync_extract_{mode}",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )

        runtime.emit({"type": "node.end", "node": f"adopt_sync_scan_{mode}"})
        return {
            "scanned_files": [rel for rel, _, _ in docs_to_process],
            "drifted_files": drifted_payload,
            "proposed_entities": [e.model_dump() for e in extracted.entities],
            "proposed_relationships": [r.model_dump() for r in extracted.relationships],
            "proposed_scenes": proposed_scenes,
            "voice_summary": extracted.voice_summary,
        }

    def _after_scan(state: AdoptSyncState) -> str:
        if not state.get("scanned_files") and not state.get("drifted_files"):
            return END
        return "adopt_approval_gate"

    async def adopt_approval_gate(state: AdoptSyncState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "adopt_approval_gate"})
        decision = interrupt(
            {
                "gate": "adopt_sync_approval",
                "mode": state.get("mode", "sync"),
                "scanned_files": state.get("scanned_files", []),
                "drifted_files": state.get("drifted_files", []),
                "proposed_entities": state.get("proposed_entities", []),
                "proposed_scenes": state.get("proposed_scenes", []),
                "voice_summary": state.get("voice_summary", ""),
            }
        )
        runtime.emit({"type": "node.end", "node": "adopt_approval_gate"})
        return {"approval": decision}

    async def commit_adopt_sync(state: AdoptSyncState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "commit_adopt_sync"})
        approval = state.get("approval") or {}
        if not approval.get("approved", True):
            runtime.emit({"type": "node.end", "node": "commit_adopt_sync", "committed": False})
            return {"commit_summary": {"committed": False}}

        approved_names = set(
            approval.get(
                "approved_entity_names",
                [e["name"] for e in state.get("proposed_entities", [])],
            )
        )
        ent_count = 0
        for item in state.get("proposed_entities", []):
            if item["name"] not in approved_names:
                continue
            existing = runtime.kb.get_entity_by_name(item["name"], kind=item["kind"])
            ent = EntityRecord(
                id=existing.id if existing else new_id(item["kind"][:3].lower()),
                project_id=runtime.project_id,
                kind=item["kind"],
                name=item["name"],
                aliases=list(item.get("aliases") or []),
                summary=item["summary"],
                kb_path=item.get("kb_path"),
            )
            vecs = await runtime.router.aembed_texts([f"{ent.name}: {ent.summary}"], project_id=runtime.project_id)
            runtime.kb.upsert_entity(ent, embedding=vecs[0] if vecs else None)
            ent_count += 1

        # Commit extracted relationships between imported entities
        for rel in state.get("proposed_relationships", []):
            src = runtime.kb.get_entity_by_name(rel["from_name"])
            dst = runtime.kb.get_entity_by_name(rel["to_name"])
            if src and dst and src.id != dst.id:
                runtime.kb.upsert_relationship(
                    from_entity_id=src.id,
                    to_entity_id=dst.id,
                    rel_type=rel["rel_type"].upper().replace(" ", "_"),
                    summary=rel.get("summary", ""),
                    from_scene_seq=1,
                    source_scene_id="adopt",
                )

        # Import promises & vocab directly from deterministic markdown parsers
        promises = runtime.md_store.read_promise_ledger(runtime.project_id)
        for p in promises:
            runtime.kb.upsert_promise(p)

        preferred, avoided = runtime.md_store.read_vocab()
        voice_md = runtime.md_store.read_text("kb/styles/voice.md") if runtime.md_store.exists("kb/styles/voice.md") else ""
        if voice_md or state.get("voice_summary") or preferred or avoided:
            current_vp = runtime.kb.get_voice_profile()
            runtime.kb.upsert_voice_profile(
                VoiceProfile(
                    project_id=runtime.project_id,
                    pov=current_vp.pov,
                    tense=current_vp.tense,
                    distance=current_vp.distance,
                    tone=state.get("voice_summary") or current_vp.tone,
                    sheet_markdown=voice_md or current_vp.sheet_markdown,
                    vocab_preferred=preferred,
                    vocab_avoided=avoided,
                )
            )

        # Register imported draft chapters/scenes in Neo4j
        scene_count = 0
        if state.get("mode") == "adopt":
            for idx, sc in enumerate(sorted(state.get("proposed_scenes", []), key=lambda s: s["chapter_number"]), start=1):
                ch_num = int(sc["chapter_number"])
                runtime.kb.upsert_chapter(
                    Chapter(
                        project_id=runtime.project_id,
                        number=ch_num,
                        title=sc["title"],
                        slug=slugify(sc["title"]),
                        status="accepted",
                        content_hash=sc["content_hash"],
                    )
                )
                sc_text = runtime.md_store.read_text(sc["rel_path"]) if runtime.md_store.exists(sc["rel_path"]) else ""
                runtime.kb.upsert_scene(
                    Scene(
                        id=new_id("sc"),
                        project_id=runtime.project_id,
                        chapter_number=ch_num,
                        scene_number=1,
                        global_seq=idx,
                        title=sc["title"],
                        status="accepted",
                        prose=sc_text,
                        summary=sc["rel_path"],
                        word_count=int(sc["word_count"]),
                        content_hash=sc["content_hash"],
                    )
                )
                scene_count += 1

        # Refresh sync hashes for all tracked markdown files on disk
        for rel, digest in runtime.md_store.compute_all_hashes().items():
            runtime.store.set_sync_hash(runtime.project_id, rel, digest)

        summary = {
            "committed": True,
            "entities_committed": ent_count,
            "promises_synced": len(promises),
            "scenes_imported": scene_count,
        }
        runtime.emit({"type": "node.end", "node": "commit_adopt_sync", "summary": summary})
        return {"commit_summary": summary}

    graph = StateGraph(AdoptSyncState)
    graph.add_node("scan_and_extract", scan_and_extract)
    graph.add_node("adopt_approval_gate", adopt_approval_gate)
    graph.add_node("commit_adopt_sync", commit_adopt_sync)
    graph.add_edge(START, "scan_and_extract")
    graph.add_conditional_edges("scan_and_extract", _after_scan, {"adopt_approval_gate": "adopt_approval_gate", END: END})
    graph.add_edge("adopt_approval_gate", "commit_adopt_sync")
    graph.add_edge("commit_adopt_sync", END)
    return graph.compile(checkpointer=runtime.checkpointer)
