"""10-node scene_pipeline LangGraph workflow (Rough Draft -> Accepted Scene -> Neo4j + Markdown)."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from novelcraft.craft.check_text import run_text_checks
from novelcraft.craft.diff import diff_delivered_vs_edited
from novelcraft.craft.habits import analyze_prose_habits
from novelcraft.domain.models import (
    CandidateFact,
    EntityRecord,
    Finding,
    OwnershipPreset,
    Promise,
    RejectedFact,
    Scene,
    SceneBrief,
    StateAssertion,
    VoiceRule,
    new_id,
    sha256_text,
    slugify,
)
from novelcraft.graphs.runtime import GraphRuntime


class CritiqueOutput(BaseModel):
    alive_elements: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class ExtractedFactItem(BaseModel):
    tier: Literal["major", "minor"] = "minor"
    entity_kind: Literal[
        "Character", "Location", "Faction", "Item", "WorldRule", "Event", "StateAssertion", "Promise", "Relationship"
    ] = "StateAssertion"
    subject_name: str
    predicate: str = ""
    value: str
    summary: str
    contradicts_existing: str | None = None


class ExtractionOutput(BaseModel):
    scene_summary: str
    candidate_facts: list[ExtractedFactItem] = Field(default_factory=list)
    proposed_voice_rules: list[str] = Field(default_factory=list)


class ScenePipelineState(TypedDict, total=False):
    run_id: str
    scene_id: str
    chapter_number: int
    scene_number: int
    global_seq: int
    scene_title: str
    pov_character_id: str | None
    rough_draft: str
    mode: Literal["full", "quick"]
    ownership: dict[str, Any]
    was_previously_accepted: bool

    context_manifest: dict[str, Any]
    query_embedding: list[float] | None
    scene_brief: dict[str, Any] | None
    draft_text: str
    deterministic_report: dict[str, Any]
    critique_findings: list[dict[str, Any]]
    alive_elements: list[str]
    revision_count: int
    revision_notes: str | None

    human_decision: Literal["accept", "revise", "redraft"]
    edited_text: str | None

    scene_summary: str
    candidate_facts: list[dict[str, Any]]
    retraction_candidates: list[dict[str, Any]]
    proposed_voice_rules: list[str]
    kb_approval: dict[str, Any]

    commit_result: dict[str, Any]


def build_scene_pipeline_graph(runtime: GraphRuntime) -> Any:
    """Compile the 10-node scene_pipeline LangGraph workflow."""

    def _make_scene(state: ScenePipelineState) -> Scene:
        return Scene(
            id=state["scene_id"],
            project_id=runtime.project_id,
            chapter_number=state["chapter_number"],
            scene_number=state["scene_number"],
            global_seq=state["global_seq"],
            title=state["scene_title"],
            pov_character_id=state.get("pov_character_id"),
            rough_draft=state.get("rough_draft", ""),
            prose=state.get("edited_text") or state.get("draft_text") or "",
            summary=state.get("scene_summary", ""),
        )

    def _ownership(state: ScenePipelineState) -> OwnershipPreset:
        raw = state.get("ownership")
        return OwnershipPreset.model_validate(raw) if raw else runtime.md_store.get_ownership()

    # 1. assemble_context
    async def assemble_context(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "assemble_context"})
        existing = runtime.kb.get_scene(state["scene_id"])
        was_accepted = bool(existing and existing.status == "accepted")
        scene = _make_scene(state)
        ownership = _ownership(state)
        query_seed = f"{state.get('scene_title', '')}\n{state.get('rough_draft', '')}".strip()
        q_vecs = await runtime.router.aembed_texts([query_seed], project_id=runtime.project_id) if query_seed else None
        query_embedding = q_vecs[0] if q_vecs else None
        packed = runtime.packer.pack_for_scene(
            scene=scene,
            rough_draft=state.get("rough_draft", ""),
            stage="story-draft",
            craft_language=ownership.craft_language,
            query_embedding=query_embedding,
        )
        runtime.emit({"type": "node.end", "node": "assemble_context", "manifest": packed.manifest})
        return {
            "ownership": ownership.model_dump(),
            "was_previously_accepted": was_accepted,
            "context_manifest": packed.manifest,
            "query_embedding": query_embedding,
            "revision_count": state.get("revision_count", 0),
        }

    # 2. plan_scene_brief
    async def plan_scene_brief(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "plan_scene_brief"})
        if state.get("mode") == "quick" or state.get("scene_brief"):
            runtime.emit({"type": "node.end", "node": "plan_scene_brief", "skipped": True})
            return {}
        scene = _make_scene(state)
        ownership = _ownership(state)
        builder = runtime.packer.make_message_builder(
            scene=scene,
            rough_draft=state.get("rough_draft", ""),
            stage="story-draft",
            craft_language=ownership.craft_language,
            query_embedding=state.get("query_embedding"),
            task_instruction=(
                "Create a concise SceneBrief for how this scene will be lived from inside POV: "
                "pov_character, want, dread, blind_spot, sensory_focus, word_budget, promises_touched, mood_tags."
            ),
        )
        brief, _ = await runtime.router.ainvoke_structured(
            "planner",
            SceneBrief,
            builder,
            project_id=runtime.project_id,
            node_name="plan_scene_brief",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )
        runtime.emit({"type": "node.end", "node": "plan_scene_brief"})
        return {"scene_brief": brief.model_dump()}

    # 3. draft_scene
    async def draft_scene(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "draft_scene"})
        ownership = _ownership(state)
        if ownership.draft == "writer" and state.get("draft_text"):
            runtime.emit({"type": "node.end", "node": "draft_scene", "skipped": True})
            return {}

        scene = _make_scene(state)
        brief = SceneBrief.model_validate(state["scene_brief"]) if state.get("scene_brief") else None
        manifest_sink: list[dict[str, Any]] = []
        builder = runtime.packer.make_message_builder(
            scene=scene,
            rough_draft=state.get("rough_draft", ""),
            stage="story-draft",
            scene_brief=brief,
            craft_language=ownership.craft_language,
            query_embedding=state.get("query_embedding"),
            task_instruction=(
                "Write the full scene prose from inside the viewpoint character (target ~600–1200 words unless "
                "the beats or Scene Brief specify otherwise). "
                "Ground emotion in concrete action and perception, match the Voice Profile and exemplars "
                "(without reusing exemplar sentences), and output only the scene prose."
            ),
            manifest_sink=manifest_sink,
        )
        chunks: list[str] = []
        streamed = False
        try:
            async for piece in runtime.router.astream(
                "drafter",
                builder,
                project_id=runtime.project_id,
                node_name="draft_scene",
                run_id=state.get("run_id"),
                on_event=runtime.emit,
            ):
                streamed = True
                chunks.append(piece)
                runtime.emit({"type": "token", "node": "draft_scene", "text": piece})
            content = "".join(chunks)
            model_label = "streamed"
        except Exception:
            if streamed:
                raise
            resp = await runtime.router.ainvoke(
                "drafter",
                builder,
                project_id=runtime.project_id,
                node_name="draft_scene",
                run_id=state.get("run_id"),
                on_event=runtime.emit,
            )
            content = resp.content
            model_label = f"{resp.provider_id}/{resp.model_id}"
            runtime.emit({"type": "token", "node": "draft_scene", "text": content})
        runtime.emit({"type": "node.end", "node": "draft_scene", "model": model_label})
        updates: dict[str, Any] = {"draft_text": content.strip()}
        if manifest_sink:
            updates["context_manifest"] = manifest_sink[0]
        return updates

    # 4. run_deterministic_checks
    async def run_deterministic_checks(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "run_deterministic_checks"})
        prose = state.get("draft_text", "")
        habit_report = analyze_prose_habits(prose)
        _, avoided = runtime.md_store.read_vocab()
        voice = runtime.kb.get_voice_profile()
        all_avoided = list(dict.fromkeys([*avoided, *voice.vocab_avoided]))
        text_findings = run_text_checks(prose, avoided_terms=all_avoided)
        det_payload = {
            "word_count": habit_report.word_count,
            "habit_counts": habit_report.counts,
            "density_per_1k": habit_report.density_per_1k,
            "findings": [f.model_dump() for f in [*habit_report.findings, *text_findings]],
        }
        runtime.emit({"type": "checks.deterministic", "report": det_payload})
        runtime.emit({"type": "node.end", "node": "run_deterministic_checks"})
        return {"deterministic_report": det_payload}

    # 5. critique_scene
    async def critique_scene(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "critique_scene"})
        scene = _make_scene(state)
        ownership = _ownership(state)
        det = state.get("deterministic_report", {})
        instruction = (
            "Audit this drafted scene for continuity contradictions against the Story Bible point-in-time state, "
            "applied Craft Checks (respecting Deliberate Overrides), and flat/AI-sounding prose. "
            "First list `alive_elements` (sharp lines, humor, exact details that MUST be preserved), "
            "then list concrete `findings`.\n\n"
            f"Deterministic habit summary: {det.get('habit_counts', {})}\n\n"
            f"Drafted Scene:\n{state.get('draft_text', '')}"
        )
        builder = runtime.packer.make_message_builder(
            scene=scene,
            rough_draft=state.get("rough_draft", ""),
            stage="story-check",
            craft_language=ownership.craft_language,
            query_embedding=state.get("query_embedding"),
            task_instruction=instruction,
        )
        critique, _ = await runtime.router.ainvoke_structured(
            "critic",
            CritiqueOutput,
            builder,
            project_id=runtime.project_id,
            node_name="critique_scene",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )
        all_findings = [*det.get("findings", []), *[f.model_dump() for f in critique.findings]]
        runtime.emit({"type": "critique.findings", "findings": all_findings, "alive_elements": critique.alive_elements})
        runtime.emit({"type": "node.end", "node": "critique_scene"})
        return {
            "critique_findings": all_findings,
            "alive_elements": critique.alive_elements,
        }

    def _after_critique(state: ScenePipelineState) -> str:
        if state.get("mode") == "quick":
            return "human_review_gate"
        ownership = _ownership(state)
        rev_count = state.get("revision_count", 0)
        findings = state.get("critique_findings", [])
        has_blocking = any(f.get("severity") in ("critical", "major") for f in findings)
        if ownership.revise == "ai" and has_blocking and rev_count < runtime.max_auto_revisions:
            return "auto_revise"
        return "human_review_gate"

    # 6. auto_revise
    async def auto_revise(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "auto_revise"})
        scene = _make_scene(state)
        ownership = _ownership(state)
        alive = state.get("alive_elements", [])
        findings = state.get("critique_findings", [])
        notes = state.get("revision_notes") or ""
        instruction = (
            "Revise the scene prose to resolve the findings and writer notes below. "
            "PRESERVE every listed alive element (do not flatten the voice); rewrite flat passages whole.\n\n"
            "Alive elements to preserve:\n" + "\n".join(f"- {a}" for a in alive) + "\n\n"
            "Findings to fix:\n" + "\n".join(f"- [{f.get('severity')}] {f.get('message')}" for f in findings) + "\n\n"
            + (f"Writer revision notes:\n{notes}\n\n" if notes else "")
            + f"Current Draft:\n{state.get('draft_text', '')}"
        )
        builder = runtime.packer.make_message_builder(
            scene=scene,
            rough_draft=state.get("rough_draft", ""),
            stage="story-revise",
            craft_language=ownership.craft_language,
            query_embedding=state.get("query_embedding"),
            task_instruction=instruction,
        )
        rev_chunks: list[str] = []
        rev_streamed = False
        try:
            async for piece in runtime.router.astream(
                "reviser",
                builder,
                project_id=runtime.project_id,
                node_name="auto_revise",
                run_id=state.get("run_id"),
                on_event=runtime.emit,
            ):
                rev_streamed = True
                rev_chunks.append(piece)
                runtime.emit({"type": "token", "node": "auto_revise", "text": piece})
            revised_content = "".join(rev_chunks)
        except Exception:
            if rev_streamed:
                raise
            resp = await runtime.router.ainvoke(
                "reviser",
                builder,
                project_id=runtime.project_id,
                node_name="auto_revise",
                run_id=state.get("run_id"),
                on_event=runtime.emit,
            )
            revised_content = resp.content
            runtime.emit({"type": "token", "node": "auto_revise", "text": revised_content})
        runtime.emit({"type": "node.end", "node": "auto_revise"})
        return {
            "draft_text": revised_content.strip(),
            "revision_count": state.get("revision_count", 0) + 1,
            "revision_notes": None,
        }

    # 7. human_review_gate (interrupt #1)
    async def human_review_gate(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "human_review_gate"})
        delivered = state.get("draft_text", "")
        runtime.store.save_delivered_snapshot(
            project_id=runtime.project_id,
            scene_id=state["scene_id"],
            chapter_number=state["chapter_number"],
            scene_number=state["scene_number"],
            delivered_text=delivered,
            delivered_hash=sha256_text(delivered),
        )
        decision = interrupt(
            {
                "gate": "human_review",
                "scene_id": state["scene_id"],
                "draft_text": delivered,
                "deterministic_report": state.get("deterministic_report", {}),
                "critique_findings": state.get("critique_findings", []),
                "alive_elements": state.get("alive_elements", []),
            }
        )
        action = decision.get("decision", "accept")
        runtime.emit({"type": "node.end", "node": "human_review_gate", "decision": action})
        return {
            "human_decision": action,
            "edited_text": decision.get("edited_text"),
            "revision_notes": decision.get("revision_notes"),
        }

    def _after_human_review(state: ScenePipelineState) -> str:
        decision = state.get("human_decision", "accept")
        if decision == "revise":
            return "auto_revise"
        if decision == "redraft":
            return "draft_scene"
        return "extract_kb_updates"

    # 8. extract_kb_updates
    async def extract_kb_updates(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "extract_kb_updates"})
        final_prose = (state.get("edited_text") or state.get("draft_text") or "").strip()
        delivered = state.get("draft_text", "").strip()
        edit_diff = diff_delivered_vs_edited(delivered, final_prose) if delivered and final_prose != delivered else None

        prior_assertions = runtime.kb.list_assertions_for_scene(state["scene_id"])
        rejected_fps = runtime.kb.list_rejected_fingerprints()

        prior_block = ""
        if prior_assertions:
            prior_block = (
                "\n\nExisting assertions previously sourced from THIS scene (flag any that are now obsolete):\n"
                + "\n".join(f"- id={a.id}: {a.subject_name} [{a.predicate}] = {a.value}" for a in prior_assertions)
            )
        diff_block = ""
        if edit_diff and edit_diff.changed:
            diff_block = (
                f"\n\nThe writer edited the AI draft ({edit_diff.counts_by_kind}). "
                "If a clear stylistic preference emerges, propose concise rules in `proposed_voice_rules`."
            )

        def _build_extract(_budget: int) -> list[Any]:
            return [
                SystemMessage(
                    content=(
                        "Extract structured Story Bible & Continuity updates from this accepted scene. "
                        "Classify each CandidateFact as `major` (plot, canon, character knowledge/location/possession, "
                        "or contradiction) or `minor` (incidental detail)."
                    )
                ),
                HumanMessage(
                    content=f"Scene: Ch {state['chapter_number']} Scene {state['scene_number']} ({state['scene_title']})\n\n"
                    f"Accepted Prose:\n{final_prose}{prior_block}{diff_block}"
                ),
            ]

        extracted, _ = await runtime.router.ainvoke_structured(
            "extractor",
            ExtractionOutput,
            _build_extract,
            project_id=runtime.project_id,
            node_name="extract_kb_updates",
            run_id=state.get("run_id"),
            on_event=runtime.emit,
        )

        # Filter out previously rejected facts
        candidates: list[dict[str, Any]] = []
        new_fingerprints: set[str] = set()
        for item in extracted.candidate_facts:
            cf = CandidateFact(
                tier=item.tier,
                action="add",
                entity_kind=item.entity_kind,
                subject_name=item.subject_name,
                predicate=item.predicate,
                value=item.value,
                summary=item.summary,
                contradicts_existing=item.contradicts_existing,
                source_scene_id=state["scene_id"],
            )
            fp = cf.fingerprint()
            if fp in rejected_fps:
                continue
            new_fingerprints.add(fp)
            data = cf.model_dump()
            data["fingerprint"] = fp
            candidates.append(data)

        # If re-editing an accepted scene, detect previously sourced assertions no longer extracted
        retractions: list[dict[str, Any]] = []
        if state.get("was_previously_accepted") and prior_assertions:
            for old in prior_assertions:
                probe = CandidateFact(
                    tier="major",
                    entity_kind="StateAssertion",
                    subject_name=old.subject_name or old.subject_id,
                    predicate=old.predicate,
                    value=old.value,
                    summary=old.value,
                )
                if probe.fingerprint() not in new_fingerprints:
                    retractions.append(
                        {
                            "assertion_id": old.id,
                            "subject_id": old.subject_id,
                            "subject_name": old.subject_name,
                            "predicate": old.predicate,
                            "value": old.value,
                        }
                    )

        # Filter out already-rejected voice rules
        existing_voice = runtime.kb.get_voice_profile()
        rejected_rules = {r.rule_text.lower().strip() for r in existing_voice.rules if r.status == "rejected"}
        clean_rules = [r for r in extracted.proposed_voice_rules if r.lower().strip() not in rejected_rules]

        runtime.emit({"type": "node.end", "node": "extract_kb_updates"})
        return {
            "scene_summary": extracted.scene_summary,
            "candidate_facts": candidates,
            "retraction_candidates": retractions,
            "proposed_voice_rules": clean_rules,
        }

    def _after_extract(state: ScenePipelineState) -> str:
        candidates = state.get("candidate_facts", [])
        retractions = state.get("retraction_candidates", [])
        rules = state.get("proposed_voice_rules", [])
        has_major_or_conflict = any(
            c.get("tier") == "major" or c.get("contradicts_existing") for c in candidates
        )
        if runtime.auto_approve_minor and not has_major_or_conflict and not retractions and not rules:
            return "commit_scene"
        return "human_kb_approval_gate"

    # 9. human_kb_approval_gate (interrupt #2)
    async def human_kb_approval_gate(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "human_kb_approval_gate"})
        approval = interrupt(
            {
                "gate": "kb_approval",
                "scene_id": state["scene_id"],
                "scene_summary": state.get("scene_summary", ""),
                "candidate_facts": state.get("candidate_facts", []),
                "retraction_candidates": state.get("retraction_candidates", []),
                "proposed_voice_rules": state.get("proposed_voice_rules", []),
            }
        )
        runtime.emit({"type": "node.end", "node": "human_kb_approval_gate"})
        return {"kb_approval": approval}

    # 10. commit_scene
    async def commit_scene(state: ScenePipelineState) -> dict[str, Any]:
        runtime.emit({"type": "node.start", "node": "commit_scene"})
        final_prose = (state.get("edited_text") or state.get("draft_text") or "").strip()
        candidates = state.get("candidate_facts", [])
        retractions = state.get("retraction_candidates", [])
        approval = state.get("kb_approval")

        if approval is None:
            # Auto-approved minor-only path
            approved_ids = {c["id"] for c in candidates}
            rejected_ids: set[str] = set()
            approved_retractions: set[str] = set()
            approved_rules: list[str] = []
            rejected_rules: list[str] = []
        else:
            approved_ids = set(approval.get("approved_fact_ids", [c["id"] for c in candidates]))
            rejected_ids = set(approval.get("rejected_fact_ids", []))
            approved_retractions = set(approval.get("approved_retraction_ids", []))
            approved_rules = list(approval.get("approved_voice_rules", []))
            rejected_rules = list(approval.get("rejected_voice_rules", []))

        # Compute optional embedding for scene summary
        emb_vecs = await runtime.router.aembed_texts(
            [state.get("scene_summary") or final_prose[:1000]],
            project_id=runtime.project_id,
        )
        summary_vec = emb_vecs[0] if emb_vecs else None

        affected_entity_ids: list[str] = []
        featured_entity_ids: list[str] = []
        committed_facts = 0

        for c in candidates:
            if c["id"] in rejected_ids:
                runtime.kb.add_rejected_fact(
                    RejectedFact(
                        project_id=runtime.project_id,
                        fingerprint=c["fingerprint"],
                        fact_summary=c["summary"],
                        reason="Declined during scene KB approval",
                    )
                )
                continue
            if c["id"] not in approved_ids:
                continue

            kind = c["entity_kind"]
            if kind in ("Character", "Location", "Faction", "Item", "WorldRule", "Event"):
                existing = runtime.kb.get_entity_by_name(c["subject_name"], kind=kind)
                ent_id = existing.id if existing else new_id(kind[:3].lower())
                ent = EntityRecord(
                    id=ent_id,
                    project_id=runtime.project_id,
                    kind=kind,
                    name=c["subject_name"],
                    summary=c["summary"],
                    source_scene_ids=[state["scene_id"]],
                )
                ent_vecs = await runtime.router.aembed_texts(
                    [f"{ent.name}: {ent.summary}"],
                    project_id=runtime.project_id,
                )
                runtime.kb.upsert_entity(ent, embedding=ent_vecs[0] if ent_vecs else None)
                featured_entity_ids.append(ent_id)
                affected_entity_ids.append(ent_id)
                committed_facts += 1
            elif kind == "Promise":
                existing_promises = runtime.kb.list_promises()
                code = f"P{len(existing_promises) + 1:02d}"
                runtime.kb.upsert_promise(
                    Promise(
                        project_id=runtime.project_id,
                        code=code,
                        description=c["summary"],
                        status="planted",
                        planted_in=f"Ch {state['chapter_number']} Sc {state['scene_number']}",
                        planted_scene_seq=state["global_seq"],
                        source_scene_ids=[state["scene_id"]],
                    )
                )
                committed_facts += 1
            else:
                # StateAssertion (ensure subject entity exists)
                sub = runtime.kb.get_entity_by_name(c["subject_name"])
                if sub is None:
                    sub = runtime.kb.upsert_entity(
                        EntityRecord(
                            id=new_id("ent"),
                            project_id=runtime.project_id,
                            kind="Character",
                            name=c["subject_name"],
                            summary=c["summary"],
                            source_scene_ids=[state["scene_id"]],
                        )
                    )
                pred = (c.get("predicate") or "STATUS").upper()
                runtime.kb.end_prior_assertions(
                    subject_id=sub.id,
                    predicate=pred,
                    at_scene_seq=state["global_seq"],
                    superseded_by_scene_id=state["scene_id"],
                )
                runtime.kb.upsert_state_assertion(
                    StateAssertion(
                        project_id=runtime.project_id,
                        subject_id=sub.id,
                        subject_name=sub.name,
                        predicate=pred,
                        value=c["value"],
                        from_scene_seq=state["global_seq"],
                        source_scene_id=state["scene_id"],
                    )
                )
                featured_entity_ids.append(sub.id)
                affected_entity_ids.append(sub.id)
                committed_facts += 1

        # Retcon provenance reconciliation
        continuity_flags: list[dict[str, Any]] = []
        if approved_retractions:
            retract_subjects = [r["subject_id"] for r in retractions if r["assertion_id"] in approved_retractions]
            flags = runtime.kb.reconcile_scene_provenance(
                scene_id=state["scene_id"],
                scene_seq=state["global_seq"],
                retracted_assertion_ids=list(approved_retractions),
                affected_entity_ids=list(dict.fromkeys([*affected_entity_ids, *retract_subjects])),
                reason=f"Scene {state['chapter_number']}.{state['scene_number']} revised",
            )
            continuity_flags = [f.model_dump() for f in flags]

        # Voice rules approved/rejected
        for r_text in approved_rules:
            runtime.kb.upsert_voice_rule(
                VoiceRule(
                    project_id=runtime.project_id,
                    rule_text=r_text,
                    status="confirmed",
                    source_scene_ids=[state["scene_id"]],
                )
            )
        for r_text in rejected_rules:
            runtime.kb.upsert_voice_rule(
                VoiceRule(
                    project_id=runtime.project_id,
                    rule_text=r_text,
                    status="rejected",
                    source_scene_ids=[state["scene_id"]],
                )
            )

        # Upsert accepted Scene in Neo4j & write Markdown
        scene = Scene(
            id=state["scene_id"],
            project_id=runtime.project_id,
            chapter_number=state["chapter_number"],
            scene_number=state["scene_number"],
            global_seq=state["global_seq"],
            title=state["scene_title"],
            pov_character_id=state.get("pov_character_id"),
            status="accepted",
            rough_draft=state.get("rough_draft", ""),
            prose=final_prose,
            summary=state.get("scene_summary", ""),
            word_count=len(final_prose.split()),
            content_hash=sha256_text(final_prose),
            needs_continuity_check=False,
        )
        runtime.kb.upsert_scene(
            scene,
            summary_embedding=summary_vec,
            featured_entity_ids=list(dict.fromkeys(featured_entity_ids)),
        )

        rel_scene_path, digest = runtime.md_store.write_scene(scene)
        runtime.store.set_sync_hash(runtime.project_id, rel_scene_path, digest)
        touched_paths = [rel_scene_path]

        # Sync Promise Ledger markdown if promises exist
        promises = runtime.kb.list_promises()
        if promises:
            p_hash = runtime.md_store.write_promise_ledger(promises)
            runtime.store.set_sync_hash(runtime.project_id, "work/spec/promise-ledger.md", p_hash)
            touched_paths.append("work/spec/promise-ledger.md")

        # Update character kb markdown files for new entities if missing
        for eid in set(affected_entity_ids):
            ent = next((e for e in runtime.kb.list_entities() if e.id == eid), None)
            if ent and ent.kind == "Character":
                rel_kb = ent.kb_path or f"kb/characters/{slugify(ent.name)}.md"
                if not runtime.md_store.exists(rel_kb):
                    kb_hash = runtime.md_store.write_text(rel_kb, f"# {ent.name}\n\n- {ent.summary}\n")
                    runtime.store.set_sync_hash(runtime.project_id, rel_kb, kb_hash)
                    touched_paths.append(rel_kb)

        git_sha = None
        if runtime.git_auto_commit:
            git_sha = runtime.md_store.git_commit_paths(
                touched_paths,
                f"Accept Ch {scene.chapter_number} Scene {scene.scene_number}: {scene.title}",
            )

        # Push Langfuse quality scores (non-blocking)
        run_id = state.get("run_id")
        if run_id:
            det = state.get("deterministic_report", {})
            runtime.observability.record_score(
                trace_id=run_id,
                name="habit_density_per_1k",
                value=float(det.get("density_per_1k", 0.0)),
            )
            runtime.observability.record_score(
                trace_id=run_id,
                name="critique_findings_count",
                value=float(len(state.get("critique_findings", []))),
            )
            was_edited = bool(state.get("edited_text") and state["edited_text"].strip() != state.get("draft_text", "").strip())
            runtime.observability.record_score(
                trace_id=run_id,
                name="human_outcome",
                value="accepted_with_edits" if was_edited else "accepted",
            )

        result = {
            "scene_id": scene.id,
            "scene_path": rel_scene_path,
            "committed_facts": committed_facts,
            "rejected_facts": len(rejected_ids),
            "retracted_assertions": len(approved_retractions),
            "continuity_flags": continuity_flags,
            "git_commit": git_sha,
        }
        runtime.emit({"type": "node.end", "node": "commit_scene", "result": result})
        return {"commit_result": result}

    graph = StateGraph(ScenePipelineState)
    graph.add_node("assemble_context", assemble_context)
    graph.add_node("plan_scene_brief", plan_scene_brief)
    graph.add_node("draft_scene", draft_scene)
    graph.add_node("run_deterministic_checks", run_deterministic_checks)
    graph.add_node("critique_scene", critique_scene)
    graph.add_node("auto_revise", auto_revise)
    graph.add_node("human_review_gate", human_review_gate)
    graph.add_node("extract_kb_updates", extract_kb_updates)
    graph.add_node("human_kb_approval_gate", human_kb_approval_gate)
    graph.add_node("commit_scene", commit_scene)

    graph.add_edge(START, "assemble_context")
    graph.add_edge("assemble_context", "plan_scene_brief")
    graph.add_edge("plan_scene_brief", "draft_scene")
    graph.add_edge("draft_scene", "run_deterministic_checks")
    graph.add_edge("run_deterministic_checks", "critique_scene")
    graph.add_conditional_edges(
        "critique_scene",
        _after_critique,
        {"auto_revise": "auto_revise", "human_review_gate": "human_review_gate"},
    )
    graph.add_edge("auto_revise", "run_deterministic_checks")
    graph.add_conditional_edges(
        "human_review_gate",
        _after_human_review,
        {
            "auto_revise": "auto_revise",
            "draft_scene": "draft_scene",
            "extract_kb_updates": "extract_kb_updates",
        },
    )
    graph.add_conditional_edges(
        "extract_kb_updates",
        _after_extract,
        {"human_kb_approval_gate": "human_kb_approval_gate", "commit_scene": "commit_scene"},
    )
    graph.add_edge("human_kb_approval_gate", "commit_scene")
    graph.add_edge("commit_scene", END)

    return graph.compile(checkpointer=runtime.checkpointer)
