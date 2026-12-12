# NovelCraft

> *Previously known as Novelforge.*

**NovelCraft** is a self-hosted, open-source novel-writing assistant that guides a story across its full lifecycle—turning rough idea drafts into full scenes and saving every accepted scene into a **Neo4j (DozerDB)** knowledge base covering your **story bible**, **writing style**, and **point-in-time continuity**, so long storylines stay consistent.

If you prefer a pure agent-skills workflow inside coding agents (Claude Code, Codex, Cursor, Gemini CLI, OpenCode), see its sibling repository: [fiction-craft-skills](https://github.com/saigauthamr/fiction-craft-skills). NovelCraft is bidirectionally compatible with `fiction-craft-skills` Markdown/Git story folders (`kb/`, `work/`).

---

## Demo Walkthrough

Watch NovelCraft attach an existing multi-chapter `fiction-craft-skills` project, index its story bible and promise ledger into DozerDB via Gemini 4, draft a new scene from a rough idea with Human Review & Two-Tier KB Approval, and explore the live Neo4j graph and model fallback settings:

[![NovelCraft Live Walkthrough](./docs/assets/novelcraft-demo-poster.png)](./docs/assets/novelcraft-demo.mp4)

> Video file: [docs/assets/novelcraft-demo.mp4](./docs/assets/novelcraft-demo.mp4) (1440×900 H.264 MP4, ~2.8 MB — also directly draggable into a GitHub README or issue for inline playback).

---

## Core Capabilities

- **Full Story Lifecycle**: Onboarding & adopting existing manuscripts (`.md`, `.docx`, `.xlsx`, or `fiction-craft-skills` repos), premise development, worldbuilding rules lab (with exploit hunt), cast design, voice selection (with ~300-word demo passages), book spec & chapter/scene beats, promise ledger, scene-first drafting, checking, revising, edit-learning, serial continuation, and plain-language steering.
- **Structured Story Bible, Style & Continuity in Neo4j (DozerDB)**:
  - Runs on **DozerDB** (`graphstack/dozerdb`) for native per-project Neo4j database isolation (with automatic `project_id` fallback if you bring Neo4j Aura Free or stock Neo4j Community).
  - Hybrid **typed temporal graph + native Neo4j 5.x HNSW vector & Lucene full-text indexes**—answering deterministic point-in-time questions (*"what does character X know as of Scene 12?"*) alongside semantic style/callback retrieval, while degrading gracefully to graph + full-text when embeddings are disabled.
  - **Two-tier approval gate (`major` / `minor`) & provenance tracking**: Nothing poisons canon silently. Re-editing an already-accepted scene diffs facts sourced from that scene and flags affected downstream scenes for continuity review.
  - **Three-layer Voice Profile**: Voice Sheet (`kb/styles/voice.md`), Learned Style Rules extracted from your edits (with rejected-rule memory), and mood-matched Approved Style Exemplars.
- **Built on LangGraph with Multi-Provider Routing & Automatic Fallback**:
  - Supports **OpenRouter, Gemini, OpenAI, Anthropic, Ollama, LMStudio, and any OpenAI-compatible endpoint** via native LangChain provider adapters.
  - Six semantic Model Slots (`planner`, `drafter`, `critic`, `reviser`, `extractor`, `embedding`) plus optional per-node overrides and live Ollama/LMStudio model discovery.
  - Automatic fallback on transport/timeout/429/5xx errors, structured-output schema exhaustion, **and** content refusals—with circuit-breaker cooldowns and **dynamic context-window re-packing** when falling back from large cloud models to smaller local models.
- **Markdown/Git Portability**: Your prose, beats, specs, and story bible remain plain Markdown files in your own folder on disk (with optional Git auto-commit and SHA-256 external-edit sync).
- **Local Web UI & One-Command Docker Startup**: Headless Python 3.12+ (`uv`) + FastAPI/SSE backend serving a React + TypeScript + Vite + Tailwind + shadcn/ui Writing Studio, Interactive Labs, Promise Ledger, and interactive Story Bible Graph Explorer. `docker compose up` launches `novelcraft` + `dozerdb` out of the box (with `host.docker.internal` wired for host-side Ollama/LMStudio and bind-mounted story folders), while native `uv` execution stays supported for local dev.
- **Optional Langfuse v3 Observability**: Full LangGraph tracing (`langfuse.langchain.CallbackHandler` + spans for Neo4j retrieval, `ContextPacker` budget/repack, deterministic checks, and `ModelRouter` fallbacks) and quality/eval Scores. Zero overhead when unset, works with external self-hosted or Cloud Langfuse, or start a local stack with `docker compose --profile langfuse up`.

---

## Quickstart

### Option 1: Docker Compose (Recommended)

```bash
cp .env.example .env
docker compose up -d
```

Open **http://localhost:8000** for the NovelCraft Web UI (DozerDB Browser is at **http://localhost:7474**).

- **Host Ollama / LMStudio**: `host.docker.internal` is pre-wired so local models running on your machine are reachable from inside the container (`http://host.docker.internal:11434` and `http://host.docker.internal:1234/v1`).
- **Story Folders**: Mounted via `${NOVELCRAFT_PROJECTS_DIR:-./projects}:/projects` (add extra bind mounts in `docker-compose.override.yml` if you want to attach a folder like Google Drive directly inside Docker).
- **Optional Self-Hosted Langfuse v3**:

```bash
docker compose --profile langfuse up -d
```

Langfuse UI runs at **http://localhost:3000**; configure your keys in `.env` or the NovelCraft **Settings** tab (or point `LANGFUSE_BASE_URL` at an existing Langfuse server or Langfuse Cloud).

### Option 2: Native Local Development & CLI

```bash
docker compose up -d dozerdb
uv sync --python 3.12
uv run novelcraft serve --reload

# In a second terminal (frontend hot reload on http://localhost:5173):
cd frontend && npm install && npm run dev
```

#### CLI Commands (`novelcraft`)

Every command supports `--json` for scripting and automation:

```bash
uv run novelcraft doctor                              # Check DozerDB, Craft Registry, providers & Langfuse
uv run novelcraft key list                            # Check masked API key status for all providers & Langfuse
uv run novelcraft key set gemini --test               # Prompt securely (hidden input) for an API key & test it
uv run novelcraft key set gemini --env-var GOOGLE_API_KEY  # Or bind to an env var (also supports --stdin / unset)
uv run novelcraft key set langfuse --public-key pk-lf-... --base-url http://localhost:3000
uv run novelcraft provider list                       # List providers & key status (also: add, remove, set-key, test)
uv run novelcraft provider set-slot drafter gemini/gemini-4-neon openrouter/anthropic/claude-sonnet-4
uv run novelcraft project list                        # List projects (also: create, attach, adopt, next, sync-scan, delete)
uv run novelcraft scene list <project>                # List scenes (also: create, draft, resume, assemble)
uv run novelcraft kb search <project> "harbor fog"    # Hybrid HNSW Vector + Lucene Full-Text GraphRAG search
uv run novelcraft kb continuity <project> -s 5        # Point-in-time StateAssertions as of Scene 5
uv run novelcraft check path/to/scene.md              # Instant zero-LLM prose habit & vocab check
```

### Option 3: MCP Server (Claude Code, Antigravity, Codex, Cursor)

Run NovelCraft as a Model Context Protocol (MCP) server over `stdio` (or `--transport streamable-http --port 8001`):

```bash
uv run novelcraft mcp
```

Example MCP client configuration (`~/.claude.json`, `.mcp.json`, or Antigravity/Cursor MCP settings):

```json
{
  "mcpServers": {
    "novelcraft": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/NovelCraft", "novelcraft", "mcp"]
    }
  }
}
```

Exposes 19 tools (`novelcraft_health`, `novelcraft_story_next`, `novelcraft_kb_search`, `novelcraft_kb_continuity`, `novelcraft_kb_entities`, `novelcraft_kb_upsert_entity`, `novelcraft_kb_promises`, `novelcraft_kb_voice`, `novelcraft_check_prose`, `novelcraft_pack_context`, `novelcraft_start_workflow`, `novelcraft_get_run`, `novelcraft_resume_run`, `novelcraft_sync_scan`, and project/scene helpers) plus 4 live JSON resources (`novelcraft://projects`, `novelcraft://project/{project}/voice|promises|story-next`).

### Running Tests

```bash
uv run pytest tests/unit                     # Fast mocked-LLM unit & LangGraph tests
uv run pytest tests/integration -m neo4j     # Live DozerDB integration tests
cd frontend && npm test && npm run build     # Frontend Vitest suite + production bundle
```

---

## Architecture Docs

- **Domain Glossary**: [GLOSSARY.md](./GLOSSARY.md)
- **Architecture Decision Records**: [docs/adr/](./docs/adr/)
  - [ADR-0001](./docs/adr/0001-markdown-canonical-with-neo4j-knowledge-graph.md): Markdown/Git Canonical Prose with Neo4j Structured Knowledge Graph
  - [ADR-0002](./docs/adr/0002-dozerdb-database-per-project-with-property-fallback.md): DozerDB Database-per-Project Isolation with Single-DB Fallback
  - [ADR-0003](./docs/adr/0003-composable-langgraph-workflows-with-sqlite-checkpointing.md): Composable Specialist LangGraph Workflows with SQLite Checkpointing
  - [ADR-0004](./docs/adr/0004-native-langchain-adapters-and-semantic-model-routing.md): Native LangChain Provider Adapters and Semantic Model Routing
  - [ADR-0005](./docs/adr/0005-scene-first-provenance-and-two-tier-canon-gate.md): Scene-First Provenance and Two-Tier Canon Approval Gate
  - [ADR-0006](./docs/adr/0006-vendored-craft-registry-from-fiction-craft-skills.md): Vendored Structured Craft Registry Derived from `fiction-craft-skills`
  - [ADR-0007](./docs/adr/0007-optional-langfuse-observability-and-docker-first-packaging.md): Optional Langfuse Observability and Docker-First Packaging
- **v1 Specification & Tickets**: `.scratch/novelcraft-v1/spec.md` and `.scratch/novelcraft-v1/issues/`

---

## History

NovelCraft began as **Novelforge**, my entry in the [Global AI Hackathon Series with Qwen Cloud](https://qwencloud-hackathon.devpost.com/). That version was built on LangGraph and ran on Qwen 3.6.

I developed it further in a private workspace and renamed it NovelCraft. It was published here in December 2026 as a v1 release, so this repository's commit history starts at that release and does not include the earlier development.

---

## License

Apache License 2.0.
