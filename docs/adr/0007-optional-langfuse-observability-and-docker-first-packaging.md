# Optional Langfuse Observability and Docker-First Packaging

Status: accepted

NovelCraft ships a multi-stage `Dockerfile` so `docker compose up` launches both `novelcraft` (FastAPI + static React UI) and `dozerdb` in two lightweight containers, configured with `extra_hosts: ["host.docker.internal:host-gateway"]` (for host-side Ollama/LMStudio) and a bind-mounted `${NOVELCRAFT_PROJECTS_DIR:-./projects}:/projects` directory alongside native `uv` execution. LLM observability uses **Langfuse v3** (`langfuse.langchain.CallbackHandler`, `@observe` spans, and Langfuse Scores) as an optional, zero-overhead integration: it activates automatically when `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` are configured (supporting external self-hosted or Cloud Langfuse), ships a self-hosted Langfuse v3 stack behind `docker compose --profile langfuse`, and keeps all prompts versioned in Git and the Craft Registry rather than in Langfuse Prompt Management.

## Considered Options

- **Always-on Langfuse in default `docker compose up`**: Adds six extra containers (web, worker, Postgres, ClickHouse, Redis, MinIO) to every local startup even for writers who do not need tracing.
- **Langfuse Prompt Management at runtime**: Allows editing prompts from the Langfuse UI, but introduces an external runtime dependency that breaks offline local writing and splits prompt provenance away from Git and `fiction-craft-skills`.
- **Host-only Python install without Dockerizing the app**: Simpler filesystem paths, but forces self-hosters to manage Python, `uv`, and Node/frontend builds manually.

## Consequences

- `novelcraft.observability` must degrade cleanly to a no-op when Langfuse credentials are unset, and all Langfuse network exports must be non-blocking so observability outages never fail a writing run.
- Provider setup presets should recognize Docker mode and offer `host.docker.internal` defaults for local Ollama and LMStudio alongside `localhost`.
