# 08 · Chapter Review, Planning & Continue LangGraph Workflows

Status: ready-for-agent
Blocked by: 07
Spec: `.scratch/novelcraft-v1/spec.md` (Sections 7.3, 7.4, 7.7)

## Goal

Implement the `chapter_review`, `planning`, and `continue` specialist LangGraph workflows so writers can plan Book Specs, Promise Ledgers, and Chapter/Scene Beats, assemble Scenes into reviewed Chapters, and continue long serials cleanly.

## Scope

- **`chapter_review` graph**:
  - Assembles ordered accepted Scenes of a Chapter into `work/drafts/chapter-<N>-<slug>.md`.
  - Runs chapter-wide deterministic checks + `critic` review across scene transitions, pacing (`scene.sequel.*`, `plot.progress.*`), and Promise advancement.
  - Writes critique report (`work/critique-reports/`) and rebuilds `work/cards/<NNN>-<slug>.md` with SHA-256 content hash.
- **`planning` graph**:
  - Supports Book Spec (`work/spec/story-spec.md`), Promise Ledger (`work/spec/promise-ledger.md` synced to Neo4j `Promise` nodes), and Chapter/Scene Beats (`work/beats/<NNN>-<slug>.md` linked to Neo4j entities and applied `story-plan/beats` Craft Checks).
  - Respects `plan == writer` (coaches/checks writer's plan without overwriting) vs. `plan == ai` (drafts plan and pauses at `interrupt()` for approval before saving).
- **`continue` graph**:
  - Loads open Promises, recent Chapter Cards, and the last full Chapter(s) from Neo4j + disk.
  - Proposes 2–3 distinct next-chapter/scene directions with trade-offs (`planner`) and hands the chosen direction off to `planning` or `scene_pipeline`.

## Acceptance Criteria

- Mocked-LLM unit tests verify `chapter_review` assembly + card hash update, `planning` approval gate under both `plan==ai` and `plan==writer` presets, and `continue` direction proposal + handoff.
- Promise Ledger Markdown and Neo4j `Promise` nodes remain in sync after planning and chapter review.
