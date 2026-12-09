# 11 · FastAPI HTTP Server, SSE Streaming & Run Manager

Status: ready-for-agent
Blocked by: 07, 08, 09, 10
Spec: `.scratch/novelcraft-v1/spec.md` (Section 9.1, 10.2)

## Goal

Expose the headless `novelcraft` core over a clean FastAPI REST + Server-Sent Events (SSE) API with real-time token/fallback streaming, cancellation, tab-refresh reconnection, and production static frontend serving.

## Scope

- Implement `novelcraft.api` FastAPI application factory (`novelcraft serve` CLI command binding `127.0.0.1:8000` by default, configurable host/port/CORS).
- Implement async Run Manager coordinating background LangGraph tasks keyed by `run_id` / `thread_id`:
  - `POST /api/projects/{id}/runs/{graph_name}` starts a run asynchronously.
  - `GET /api/runs/{run_id}/stream` streams typed SSE events (`node.start`, `node.end`, `token`, `model.fallback`, `checks.deterministic`, `critique.findings`, `interrupt.required`, `run.completed`, `run.error`, `run.cancelled`) with event replay buffer for seamless browser-refresh reconnection.
  - `POST /api/runs/{run_id}/resume` resumes an `interrupt()` checkpoint with validated user payload.
  - `POST /api/runs/{run_id}/cancel` cancels the active asyncio task cleanly.
  - `GET /api/runs/{run_id}` returns full persisted run state and telemetry.
- Implement REST routers for Projects (create, attach existing folder, settings, `story-next`, sync scan/apply), Chapters & Scenes (CRUD, assemble, file read/write), Knowledge Base (entities CRUD, graph subgraph JSON, point-in-time continuity query, Promises, Voice Profile/Rules/Samples, Rejected Facts, Deliberate Overrides), Providers & Model Slots (CRUD with masked keys, `test` + Ollama/LMStudio model discovery, telemetry with optional `langfuse_trace_url`), and Observability (`GET/PUT /api/observability/langfuse` with masked secret key, `POST /api/observability/langfuse/test`).
- Serve pre-built `frontend/dist` static bundle with SPA fallback when present.

## Acceptance Criteria

- FastAPI `TestClient` / `httpx.AsyncClient` unit tests verify full `scene_pipeline` execution via SSE stream → `interrupt.required` → `/resume` → `run.completed`, cancellation, reconnect replay, and masked API key responses.
- Zero secrets appear in any API response or structured log output.
