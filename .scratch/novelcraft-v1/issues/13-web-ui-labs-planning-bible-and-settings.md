# 13 · Web UI: Interactive Labs, Planning, Story Bible Graph & Settings

Status: ready-for-agent
Blocked by: 12
Spec: `.scratch/novelcraft-v1/spec.md` (Section 9.2)

## Goal

Implement the remaining full-lifecycle Web UI views: Interactive Labs, Spec & Beats Board, Promise Ledger, Story Bible & Interactive Neo4j Graph Explorer, and Settings.

## Scope

- **Interactive Labs view**: Tabbed chat + structured proposal workspace for `Develop`, `Worldbuild` (live `WorldRule` ability table + Exploit Hunt panel), `Cast` (character sheet preview + relationship preview), `Voice` (side-by-side ~300-word demo passage comparator + blend/approve), `Steer` (numbered patch impact cards), and `Learn`.
- **Spec & Beats Board**: Book Spec Markdown editor, Chapter & Scene beat cards with drag-to-reorder, applied Craft Check badges, and "Continue Serial" trigger.
- **Promise Ledger**: Filterable table (`planned`/`planted`/`advancing`/`paid`/`dropped`) with oldest-unpaid highlight, inline status updates, and click-through to planted/advanced Scenes.
- **Story Bible & Interactive Neo4j Graph Explorer**: Interactive node/edge graph visualizer (React Flow or Cytoscape) with label filters, search, entity sheet editor, **temporal `as of Scene N` time slider** showing point-in-time state, plus Rejected Facts and Deliberate Overrides managers.
- **Settings view**: Ownership Preset editor, Provider Credentials manager (masked keys / `${ENV_VAR}` references) with **"Test Connection & Discover Models"** button for Ollama/LMStudio/OpenRouter/OpenAI-compat (with Docker `host.docker.internal` presets), drag-to-order **Model Slot Fallback Chains** + per-node overrides, DozerDB connection/isolation status badge (`database` vs. `property`), **Langfuse v3 Observability** panel (Base URL, Public Key, masked Secret Key, Enable toggle, Test Connection), Markdown/Git Sync scanner & diff preview, and Run/Fallback Telemetry log table (with clickable Langfuse trace links when enabled).

## Acceptance Criteria

- All views integrate cleanly with the FastAPI backend and build cleanly via `pnpm build`.
- Vitest tests verify Model Slot fallback-chain reordering, Provider test/discovery UI state, Promise Ledger filtering, and Story Bible time-slider query triggering.
