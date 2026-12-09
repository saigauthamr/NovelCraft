# 01 · Repo Scaffold, Packaging, SQLite Store & DozerDB Docker Compose

Status: ready-for-agent
Spec: `.scratch/novelcraft-v1/spec.md` (Sections 3, 4.3, 10.1), `docs/adr/0007-optional-langfuse-observability-and-docker-first-packaging.md`

## Goal

Bootstrap the `novelcraft` Python 3.12+ (`uv`) package, Apache 2.0 licensing, Docker-first packaging (`Dockerfile` + `docker-compose.yml` running `novelcraft` + `dozerdb`, plus `--profile langfuse`), app-local configuration (`~/.novelcraft/` or `/data/novelcraft`), and the SQLite operational database so all downstream tickets can build and test cleanly.

## Scope

- Initialize `pyproject.toml` (Python 3.12+, `uv`, `src/novelcraft/` layout, `novelcraft` CLI entry point, `langfuse` SDK v3 dependency, pytest + ruff + mypy/pyright dev dependencies).
- Add Apache License 2.0 `LICENSE` and `NOTICE` (attributing `fiction-craft-skills` and upstream inspirations).
- Add multi-stage `Dockerfile` (frontend build stage + Python 3.12 `uv` runtime stage) and `docker-compose.yml`:
  - Default `docker compose up`: starts `novelcraft` (port `8000`, `extra_hosts: ["host.docker.internal:host-gateway"]` for host Ollama/LMStudio, `${NOVELCRAFT_PROJECTS_DIR:-./projects}:/projects` bind mount, persistent `/data/novelcraft` volume) and `dozerdb` (`graphstack/dozerdb`, ports `7474`, `7687`, persistent volumes, healthcheck).
  - Optional `--profile langfuse`: full self-hosted Langfuse v3 stack (web, worker, Postgres, ClickHouse, Redis, MinIO) pre-wired to `novelcraft` via internal Docker networking.
- Add `.env.example` (including DozerDB, provider keys, `NOVELCRAFT_PROJECTS_DIR`, and optional `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL`).
- Implement `novelcraft.config`: app settings, data-dir bootstrap (`~/.novelcraft/` locally or `NOVELCRAFT_DATA_DIR=/data/novelcraft` in Docker), `.env` loading, masked credential storage helpers (`env:VAR_NAME` or app-local secret store; never writes secrets into Project folders), and optional Langfuse settings.
- Implement `novelcraft.storage.sqlite`: schema migrations & typed repositories for `projects`, `providers`, `model_slots`, `workflow_runs`, `llm_events`, `delivered_snapshots`, and `sync_hashes`.
- Add initial `tests/unit/` harness covering config resolution and SQLite repository CRUD.

## Acceptance Criteria

- `uv sync && uv run pytest tests/unit` passes cleanly with zero external services required.
- `docker compose config` validates the default 2-container stack (`novelcraft` + `dozerdb`), and `docker compose --profile langfuse config` validates cleanly with Langfuse v3 services enabled.
- API keys (provider & Langfuse) stored via config helpers are masked in serialized outputs and never written inside a Project's root directory.
