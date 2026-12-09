# 10 · Adopt/Sync & Edit-Learning LangGraph Workflows

Status: ready-for-agent
Blocked by: 07
Spec: `.scratch/novelcraft-v1/spec.md` (Sections 7.6, 7.7)

## Goal

Implement the `adopt_sync` workflow (importing existing story repos/documents and reconciling external Markdown edits into Neo4j) and the `edit_learning` workflow (learning writer preferences from post-draft prose edits).

## Scope

- **`adopt_sync` graph**:
  - **Adopt mode**: Runs `craft.adopt` over an existing folder (`.md`, `.docx`, `.xlsx`, or existing `fiction-craft-skills` repo), preserves originals untouched, writes `work/adopt/provenance.md`, imports `AGENTS.md` settings, `kb/`, `work/spec/`, `work/beats/`, and `work/drafts/`, uses `extractor` to propose initial Neo4j Canon + Voice Profile + Promises, pauses at `interrupt()` for approval, then commits and records SHA-256 `sync_hashes`.
  - **Sync mode**: Scans tracked `kb/` and `work/` files for SHA-256 hash drift from external editors, runs `extractor` on changed files only to propose targeted Neo4j reconciliation diffs, pauses at `interrupt()` for confirmation, then updates Neo4j and `sync_hashes`.
- **`edit_learning` graph**:
  - Compares a Scene/Chapter's `delivered_snapshots` text (or Git baseline commit) against the writer's edited prose using `craft.diff`.
  - Classifies edits, asks follow-up questions only for unexplained changes (`interrupt()`), proposes concise `Learned Style Rule`s (`VoiceRule`) requiring confirmation or multi-edit pattern evidence, records declined lessons (`status=rejected`) so they are never proposed again, optionally stars standout edited paragraphs as `StyleSample` exemplars (with embeddings), updates `kb/styles/voice.md`, and cleans up the delivered snapshot.

## Acceptance Criteria

- Mocked-LLM unit tests verify importing a fixture `fiction-craft-skills` project (with `AGENTS.md`, `kb/`, `work/spec/promise-ledger.md`, `work/beats/`, `work/drafts/`) without modifying any original source files.
- External Markdown edit sync only processes files whose SHA-256 hash changed and never mutates Neo4j before user approval.
- `edit_learning` saves confirmed `VoiceRule`s, suppresses previously rejected lessons on subsequent runs, and deletes the delivered snapshot after completion.
