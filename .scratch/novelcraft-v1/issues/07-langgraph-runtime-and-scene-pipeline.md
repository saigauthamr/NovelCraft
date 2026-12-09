# 07 · LangGraph Runtime & 10-Node Scene Pipeline

Status: ready-for-agent
Blocked by: 03, 04, 05, 06
Spec: `.scratch/novelcraft-v1/spec.md` (Sections 7.2, 7.3), `docs/adr/0003-composable-langgraph-workflows-with-sqlite-checkpointing.md`, `docs/adr/0005-scene-first-provenance-and-two-tier-canon-gate.md`

## Goal

Build the shared `GraphRuntime` (with `AsyncSqliteSaver` checkpointing) and the core 10-node `scene_pipeline` LangGraph workflow turning a Rough Draft into an accepted Scene committed to Neo4j and Markdown.

## Scope

- Implement `novelcraft.graphs.runtime.GraphRuntime` wiring Neo4j repository, `ModelRouter`, `ContextPacker`, `CraftRegistry`, `Observability` (injecting `langfuse.langchain.CallbackHandler` into LangGraph run config with `thread_id` mapped to `session_id` and trace tags for `project_id`, `chapter`, `scene`, and `graph_name`), Markdown/Git store, SQLite operational DB, and `AsyncSqliteSaver`.
- Implement `scene_pipeline` with typed `ScenePipelineState`:
  1. `assemble_context`
  2. `plan_scene_brief` (`planner`, skipped in `quick` mode or when writer provided full scene beats)
  3. `draft_scene` (`drafter` streaming prose; bypassed when `draft == writer`)
  4. `run_deterministic_checks` (`habits`, `check_text`, `vocab`)
  5. `critique_scene` (`critic` continuity + Craft Checks + flatness/AI-tells)
  6. `auto_revise` (`reviser`, runs only when `revise == ai` and major findings exist up to `max_auto_revisions`; extracts and preserves "what is alive", rewrites flat passages whole, loops back to deterministic checks)
  7. `human_review_interrupt` (`interrupt()`: persists delivered snapshot; accepts user edits, revision notes, re-draft request, or Accept)
  8. `extract_kb_updates` (`extractor` + `diff.py`: Candidate Facts tagged `major`/`minor`, contradictions, `RejectedFact` filtering, provenance diff if re-editing an accepted Scene, and optional style-lesson proposals if user edited prose)
  9. `human_kb_approval_interrupt` (`interrupt()`: skipped only when `auto_approve_minor` is on and zero `major`/contradiction/removal items exist)
  10. `commit_scene` (transactional Neo4j write + embeddings + `RejectedFact` persistence + downstream `needs_continuity_check` flags on retcon + Markdown scene/chapter & `kb/` update + sync hash refresh + optional Git commit + push Langfuse Scores for deterministic habit density, critique Finding count, and human accept/edit/reject outcome when observability is enabled).

## Acceptance Criteria

- Mocked-LLM unit tests exercise every branch: `draft==ai`/`revise==ai` auto-revise loop, `revise==writer` skip, human revision-note loop, Accept with edits, `auto_approve_minor` bypass vs. `major`/contradiction pause, Rejected Fact suppression, and re-editing an already-accepted Scene.
- Checkpointed graph state survives process restart and resumes cleanly from both `interrupt()` points via SQLite thread ID.
