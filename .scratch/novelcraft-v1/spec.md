# NovelCraft v1 Architecture & Product Specification

## 1. Overview & Goals

**NovelCraft** is a self-hosted, open-source, single-user novel-writing assistant that guides a story across its **full lifecycle**—from first premise and worldbuilding through scene-by-scene drafting, critique, revision, edit-learning, and steering—while maintaining a structured Neo4j knowledge graph for the **Story Bible**, **Voice Profile**, and **point-in-time Continuity**.

### Core Principles
1. **Scene-first inside Chapters**: Writers turn a Rough Draft or scene beat into a full Scene, review and accept it, and immediately commit approved Canon into Neo4j before drafting the next Scene. Accepted Scenes assemble cleanly into Chapter Markdown files (`work/drafts/chapter-N-*.md`).
2. **Trust is explicit; Canon is never silently mutated**: Every extracted Candidate Fact passes a two-tier approval gate (`major` vs. `minor`, plus detected contradictions) before writing to Neo4j or `kb/`. Rejected Facts are remembered and never re-proposed.
3. **Human-readable Markdown/Git portability**: Every Project's prose, specs, beats, and Story Bible live in a `fiction-craft-skills`-compatible Markdown/Git folder (`kb/`, `work/`) anywhere on disk, synced bidirectionally with Neo4j via content-hash detection.
4. **Right model for every step, resilient by default**: Built on LangGraph with six semantic Model Slots (`planner`, `drafter`, `critic`, `reviser`, `extractor`, `embedding`), supporting OpenRouter, Gemini, OpenAI, Anthropic, Ollama, LMStudio, and arbitrary OpenAI-compatible endpoints—with automatic Fallback Chains across transport/rate-limit errors, structured-output validation exhaustion, and content refusals.
5. **Writer ownership**: Every Project configures an Ownership Preset (`plan`, `draft`, `revise` owned by `writer` or `ai`, plus `craft-language` level and `check-in` cadence) honored by every workflow.

### Non-Goals (v1)
- Multi-user authentication, cloud multi-tenancy, or collaborative real-time multiplayer editing.
- Model fine-tuning / LoRA training pipelines.
- Background filesystem watchers that auto-invoke LLMs on every keystroke or file save.
- Standalone native desktop binaries (Electron/Tauri); v1 ships a local Web UI served by FastAPI.

---

## 2. System Architecture

```mermaid
flowchart TB
    UI["React + Vite + Tailwind + shadcn/ui Web UI"]
    API["FastAPI HTTP + SSE Server"]
    Core["Headless Python Core (novelcraft)"]

    subgraph Runtime["LangGraph Runtime"]
        Inspector["Deterministic story-next Inspector"]
        Graphs["Specialist Graphs\n(scene_pipeline, chapter_review, planning,\ninteractive_lab, adopt_sync, edit_learning)"]
        Packer["Model-Aware ContextPacker"]
        Router["ModelRouter + Fallback Chains\n+ Circuit Breaker"]
        Craft["Vendored Craft Registry\n+ Deterministic Checkers"]
        Obs["Observability\n(Optional Langfuse v3 Tracing & Scores)"]
    end

    subgraph Storage["Persistence Layer"]
        Neo4j["DozerDB / Neo4j 5.x\n(Per-Project DB or project_id Fallback)\nTyped Temporal Graph + Vector + Full-Text"]
        SQLite["Local SQLite\n(LangGraph Checkpoints, Providers,\nTelemetry, Sync Hashes)"]
        Disk["Project Folder on Disk\n(kb/, work/, AGENTS.md, Optional Git)"]
    end

    subgraph Providers["LLM & Embedding Providers"]
        Cloud["Anthropic · Gemini · OpenAI · OpenRouter"]
        Local["Ollama · LMStudio · OpenAI-Compatible"]
    end

    UI <-->|"REST + SSE Stream"| API
    API --> Core
    Core --> Runtime
    Graphs --> Packer
    Graphs --> Router
    Graphs --> Craft
    Graphs -.-> Obs
    Router -.-> Obs
    Router --> Cloud
    Router --> Local
    Packer --> Neo4j
    Packer --> Disk
    Graphs <--> SQLite
    Graphs <--> Neo4j
    Graphs <--> Disk
```

### Architectural Boundaries
- **Headless Core (`novelcraft`)**: Zero FastAPI or UI imports. Any workflow can be invoked directly from Python tests, a future CLI, or an MCP server.
- **FastAPI Layer (`novelcraft.api`)**: Thin HTTP/SSE adapter exposing project CRUD, provider management, graph execution/streaming/resume/cancel, KB browsing, and sync previews. In production, serves the pre-built React static bundle from `frontend/dist`.
- **Persistence Separation**:
  - **Markdown/Git on disk**: Canonical prose, specs, beats, and human-edited Story Bible files (`ADR-0001`).
  - **DozerDB / Neo4j 5.x**: Live structured Story Bible, temporal Continuity, Promise Ledger graph, and 3-layer Voice Profile with native vector & Lucene full-text indexes (`ADR-0002`).
  - **Local SQLite (`~/.novelcraft/novelcraft.db`)**: LangGraph thread checkpoints, registered Projects, provider endpoints & masked credentials, model routing & fallback telemetry, and file sync hashes (`ADR-0003`, `ADR-0004`).

---

## 3. Repository & Package Layout

```text
NovelCraft/
├── README.md
├── LICENSE                          # Apache License 2.0
├── GLOSSARY.md
├── AGENTS.md
├── CLAUDE.md
├── docker-compose.yml               # Default novelcraft + graphstack/dozerdb (+ --profile langfuse)
├── Dockerfile                       # Multi-stage React UI + Python uv backend image
├── pyproject.toml                   # Python 3.12+, uv workspace config
├── docs/
│   ├── adr/                         # Architectural Decision Records (0001..0007)
│   └── agents/
├── scripts/
│   └── sync_craft_registry.py       # Dev tool: sync vendored registry from fiction-craft-skills
├── src/novelcraft/
│   ├── __init__.py
│   ├── config/                      # App settings, ~/.novelcraft/ store, .env & secret resolution
│   ├── domain/                      # Pure Pydantic models (Project, Chapter, Scene, Facts, Voice, Findings)
│   ├── observability/               # Optional Langfuse v3 CallbackHandler, @observe spans, Scores, no-op fallback
│   ├── llm/                         # ModelRouter, provider adapters, refusal/schema detection, circuit breaker, discovery
│   ├── kb/                          # Neo4j/DozerDB driver, capability probe, schema/indexes, temporal queries, provenance
│   ├── storage/                     # SQLite operational DB, Markdown/Git file repository, hash sync, AGENTS.md parser
│   ├── craft/                       # Vendored Craft Registry (YAML/JSON) + ported deterministic checkers
│   │   ├── registry/                # checks.yaml, frameworks.yaml, stage_map.yaml, prose_craft.md, ai_tells.yaml
│   │   ├── habits.py                # Deterministic prose habit counter
│   │   ├── check_text.py            # Deterministic text/vocab/continuity surface checker
│   │   ├── cards.py                 # Content-hash Chapter Card builder & staleness checker
│   │   ├── diff.py                  # Delivered-vs-edited Scene/Chapter diff analyzer
│   │   ├── adopt.py                 # .md/.docx/.xlsx/fiction-craft-skills importer & provenance
│   │   └── inspector.py             # Deterministic story-next recommender
│   ├── context/                     # Model-aware ContextPacker & fallback re-packing
│   ├── graphs/                      # Composable LangGraph specialist workflows
│   │   ├── runtime.py               # Shared GraphRuntime DI container & SQLite checkpointer
│   │   ├── scene_pipeline.py        # 10-node rough-draft -> scene -> check -> revise -> accept -> commit
│   │   ├── chapter_review.py        # Scene assembly -> chapter markdown -> chapter checks -> card rebuild
│   │   ├── planning.py              # Book spec, promise ledger, chapter & scene beats
│   │   ├── interactive_lab.py       # develop, worldbuild, cast, voice, steer, learn
│   │   ├── adopt_sync.py            # Project import & external Markdown reconciliation
│   │   └── edit_learning.py         # Post-edit diff -> Learned Style Rules & Style Exemplars
│   └── api/                         # FastAPI app, REST routers, SSE run streamer, static UI mount
├── frontend/                        # React + TypeScript + Vite + Tailwind + shadcn/ui
│   ├── package.json
│   └── src/
│       ├── api/                     # Typed REST client & SSE hook
│       ├── components/              # Editor, DiffViewer, KBApprovalModal, GraphExplorer, ModelSlotEditor
│       └── pages/                   # Studio, Labs, SpecBeats, PromiseLedger, StoryBible, Settings
└── tests/
    ├── unit/                        # Fast mocked-LLM unit & LangGraph tests
    ├── integration/                 # DozerDB/Neo4j integration tests
    └── evals/                       # Opt-in live LLM prose & continuity smoke evals
```

---

## 4. Data Architecture

### 4.1 Markdown/Git Project Layout (`fiction-craft-skills` Compatible)

Each Project attaches to any directory on disk (either newly scaffolded under a configurable default workspace or an existing folder like a `fiction-craft-skills` repo):

```text
<project-root>/
├── AGENTS.md                        # Contains <!-- story-settings:start --> Ownership Preset table
├── kb/
│   ├── characters/<slug>.md
│   ├── world/<slug>.md
│   ├── timeline/<slug>.md
│   ├── canon/<slug>.md
│   ├── styles/voice.md              # Voice Sheet + confirmed Learned Style Rules
│   ├── samples/<slug>.md            # Approved Style Exemplars
│   ├── issues/<slug>.md             # Open cross-chapter issues
│   └── vocab.md                     # Canonical terms, aliases, and avoided terms
└── work/
    ├── spec/
    │   ├── story-spec.md
    │   └── promise-ledger.md
    ├── beats/<NNN>-<slug>.md        # Chapter & ordered Scene beats
    ├── drafts/
    │   ├── chapter-<N>-<slug>.md    # Assembled chapter prose
    │   └── scenes/                  # Optional scene source files (chapter-N-scene-M.md) before/alongside assembly
    ├── cards/<NNN>-<slug>.md        # Derived Chapter Cards with SHA-256 source hash
    ├── critique-reports/<slug>.md   # Open/resolved Findings
    ├── brainstorm/<slug>.md         # Undecided lab notes
    └── adopt/provenance.md          # Import source hashes (originals untouched)
```

- **No secrets in Project folders**: API keys, provider endpoints, and SQLite checkpoints live strictly under app-local `~/.novelcraft/`.
- **Optional Git auto-commit**: Configurable per Project (`git_auto_commit: bool`). When enabled, committing an accepted Scene or approved KB sync runs a clean Git commit on touched story files using the repo's configured human Git identity. When a Project already uses Git history (like the Pokemon repo), `_previous/` and `_delivered/` folders are skipped in favor of SQLite delivered-snapshots + Git commits.

### 4.2 DozerDB / Neo4j 5.x Knowledge Graph Schema

#### Isolation Mode Auto-Detection (`ADR-0002`)
On connection startup, `Neo4jConnectionManager` probes multi-database support (`SHOW DATABASES` / `CREATE DATABASE` privilege check):
- **`database` mode (default on DozerDB / Neo4j Enterprise)**: Each Project gets its own dedicated database `nc_<slug>` (normalized to Neo4j naming rules, max 63 chars, `[a-z0-9]`).
- **`property` mode (automatic fallback on Neo4j Aura Free / stock Community)**: All Projects share the default `neo4j` database; every node carries `project_id: string` and every repository Cypher/vector/full-text query injects a mandatory `$project_id` predicate.

#### Core Node Labels
| Label | Key Properties | Purpose |
| --- | --- | --- |
| `Story` | `id`, `project_id`, `title`, `slug`, `genre`, `settings_json`, `updated_at` | Root metadata node |
| `Chapter` | `id`, `project_id`, `number`, `title`, `slug`, `status`, `card_summary`, `content_hash`, `needs_continuity_check` | Ordered chapters (`(:Chapter)-[:NEXT]->(:Chapter)`) |
| `Scene` | `id`, `project_id`, `chapter_number`, `scene_number`, `global_seq`, `title`, `pov_character_id`, `status` (`draft`\|`awaiting_review`\|`accepted`), `summary`, `rough_draft`, `word_count`, `content_hash`, `needs_continuity_check`, `summary_embedding` | Ordered scenes (`(:Scene)-[:NEXT]->(:Scene)`), `(:Chapter)-[:HAS_SCENE]->(:Scene)` |
| `Character` | `id`, `project_id`, `name`, `aliases`, `role`, `summary`, `wants`, `needs`, `flaws`, `capabilities`, `source_scene_ids`, `kb_path`, `embedding` | Story Bible character sheet |
| `Location` | `id`, `project_id`, `name`, `aliases`, `description`, `parent_location_id`, `source_scene_ids`, `kb_path`, `embedding` | Places & spatial hierarchy |
| `Faction` | `id`, `project_id`, `name`, `aliases`, `goals`, `summary`, `source_scene_ids`, `kb_path`, `embedding` | Groups, clans, institutions |
| `Item` | `id`, `project_id`, `name`, `aliases`, `description`, `properties`, `source_scene_ids`, `kb_path`, `embedding` | Significant objects |
| `WorldRule` | `id`, `project_id`, `name`, `category` (`magic`\|`physics`\|`culture`\|`taboo`), `rule_text`, `costs`, `limits`, `counters`, `source_scene_ids`, `kb_path`, `embedding` | World/magic rules & constraints |
| `Event` | `id`, `project_id`, `title`, `summary`, `timeline_label`, `scene_seq`, `source_scene_id`, `embedding` | Chronological events |
| `StateAssertion` | `id`, `project_id`, `subject_id`, `predicate` (`LOCATION`\|`POSSESSES`\|`KNOWS`\|`HEALTH`\|`STATUS`\|`RELATIONSHIP`\|`CUSTOM`), `object_ref`, `value`, `from_scene_seq`, `to_scene_seq`, `source_scene_id`, `superseded_by_scene_id`, `status` (`active`\|`ended`\|`retracted`) | Point-in-time continuity assertions |
| `Promise` | `id`, `project_id`, `code` (`P01`...), `description`, `status` (`planned`\|`planted`\|`advancing`\|`paid`\|`dropped`), `planted_scene_seq`, `last_advanced_scene_seq`, `paid_scene_seq`, `source_scene_ids` | Promise Ledger graph |
| `VoiceProfile` | `id`, `project_id`, `pov`, `tense`, `distance`, `cadence`, `tone`, `sheet_markdown`, `vocab_preferred`, `vocab_avoided` | Layer 1 of Voice Profile |
| `VoiceRule` | `id`, `project_id`, `rule_text`, `category`, `status` (`proposed`\|`confirmed`\|`rejected`), `evidence_count`, `source_scene_ids` | Layer 2: Learned Style Rules & rejected rule memory |
| `StyleSample` | `id`, `project_id`, `title`, `mood_tags`, `excerpt`, `notes`, `source_scene_id`, `embedding` | Layer 3: Approved Style Exemplars |
| `RejectedFact` | `id`, `project_id`, `fingerprint`, `fact_summary`, `reason`, `rejected_at` | Prevents re-proposing declined Candidate Facts |
| `DeliberateOverride` | `id`, `project_id`, `check_id`, `scope` (`project`\|`chapter`\|`scene`), `target_id`, `reason` | Intentional Craft Check breaks |

#### Key Relationships
- Structural: `(:Story)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SCENE]->(:Scene)`, `(:Chapter)-[:NEXT]->(:Chapter)`, `(:Scene)-[:NEXT]->(:Scene)`
- Participation & Continuity: `(:Scene)-[:POV]->(:Character)`, `(:Scene)-[:FEATURES]->(:Character|:Location|:Faction|:Item)`, `(:Scene)-[:ESTABLISHES {tier}]->(:StateAssertion|:Event|:WorldRule)`, `(:Character|:Location|:Faction|:Item)-[:HAS_STATE]->(:StateAssertion)`, `(:Character)-[:RELATES_TO {type, summary, from_scene_seq, to_scene_seq, source_scene_id}]->(:Character|:Faction)`
- Promises: `(:Scene)-[:PLANTS|:ADVANCES|:PAYS_OFF|:DROPS]->(:Promise)`
- Style: `(:Story)-[:HAS_VOICE]->(:VoiceProfile)`, `(:VoiceProfile)-[:HAS_RULE]->(:VoiceRule)`, `(:VoiceProfile)-[:HAS_SAMPLE]->(:StyleSample)`

#### Point-in-Time Continuity Queries
Because every `Scene` has a monotonic `global_seq` and every `StateAssertion` carries `[from_scene_seq, to_scene_seq)`, `ContextPacker` and `critique_scene` deterministically query state as of scene $S$:
```cypher
MATCH (e {id: $entity_id})-[:HAS_STATE]->(sa:StateAssertion)
WHERE sa.status <> 'retracted'
  AND sa.from_scene_seq <= $target_seq
  AND (sa.to_scene_seq IS NULL OR sa.to_scene_seq > $target_seq)
RETURN sa
```
This answers exact questions—*"What does Jonah know as of Scene 12?", "Where is the guitar?", "Is character X alive or injured?"*—without relying on fuzzy vector search alone.

#### Indexes
- Uniqueness/lookup constraints on `(id)` (and `(project_id, id)` in `property` mode), plus indexes on `Scene(global_seq)`, `StateAssertion(subject_id, from_scene_seq, to_scene_seq)`, `Promise(status)`.
- **Native Neo4j 5.x HNSW Vector Indexes** on `Scene.summary_embedding`, `Character.embedding`, `Location.embedding`, `WorldRule.embedding`, `Event.embedding`, `StyleSample.embedding` (dimensions dynamically matched to the configured `embedding` Model Slot, cleanly recreated on embedding model change, and skipped when `embedding` is `disabled`).
- **Lucene Full-Text Indexes** across entity names/aliases/summaries, scene summaries, and world rules—always active, providing instant zero-API-key recall when embeddings are disabled.

### 4.3 Local SQLite Operational Database (`~/.novelcraft/novelcraft.db`)
- **LangGraph checkpoints**: Managed by `AsyncSqliteSaver` (`langgraph-checkpoint-sqlite`).
- **`projects`**: `id`, `slug`, `title`, `root_path`, `neo4j_database`, `git_auto_commit`, `auto_approve_minor`, `created_at`, `last_opened_at`.
- **`providers`**: `id`, `name`, `kind` (`anthropic`\|`gemini`\|`openai`\|`openrouter`\|`ollama`\|`lmstudio`\|`openai_compat`), `base_url`, `api_key_ref` (`env:VAR_NAME` or app-local encrypted/masked secret), `default_headers_json`, `enabled`.
- **`model_slots`**: `slot_name` (`planner`\|`drafter`\|`critic`\|`reviser`\|`extractor`\|`embedding`), `node_override` (nullable), `chain_json` (ordered list of `{provider_id, model_id, context_window, max_output_tokens, temperature, extra_params}`), `project_id` (nullable for global defaults vs. per-Project overrides).
- **`workflow_runs` & `llm_events`**: Run status, thread ID, node timings, token counts, estimated cost, and **every fallback event** (`slot`, `node`, `failed_model`, `failure_kind`, `replacement_model`, `repacked_context`).
- **`delivered_snapshots`**: Exact text of AI-drafted Scenes at handoff for `edit_learning` diffing (deleted after lessons are processed).
- **`sync_hashes`**: `project_id`, `rel_path`, `sha256`, `last_synced_at` for external Markdown edit detection.

---

## 5. Model Router & Automatic Fallback

### 5.1 Supported Providers
All providers are adapted through official LangChain chat/embedding clients behind a uniform `ModelRouter` interface (`ADR-0004`):
- **Anthropic**: `langchain-anthropic` (`ChatAnthropic`, with prompt caching markers where supported).
- **Gemini**: `langchain-google-genai` (`ChatGoogleGenerativeAI`, `GoogleGenerativeAIEmbeddings`).
- **OpenAI**: `langchain-openai` (`ChatOpenAI`, `OpenAIEmbeddings`).
- **OpenRouter**: `langchain-openai` (`ChatOpenAI` with `base_url="https://openrouter.ai/api/v1"`, custom `HTTP-Referer` / `X-Title` headers).
- **Ollama**: `langchain-ollama` (`ChatOllama`, `OllamaEmbeddings`) + discovery via `GET /api/tags`.
- **LMStudio**: `langchain-openai` (`ChatOpenAI` with configurable local `base_url`, default `http://localhost:1234/v1`) + discovery via `GET /v1/models`.
- **Custom OpenAI-Compatible**: `langchain-openai` (`ChatOpenAI` with user-supplied `base_url`, optional API key, optional custom headers, and optional `/v1/models` probe).

### 5.2 Model Slots & Resolution Order
Six semantic Model Slots:
1. **`planner`**: Idea development, worldbuilding, cast sheets, book spec, chapter/scene beats, steering impact analysis, Scene Brief planning.
2. **`drafter`**: Turning Rough Drafts + Scene Briefs into full Scene prose, `story-voice` 300-word demo passages, `continue` drafting.
3. **`critic`**: Continuity audits against Neo4j state, Craft Check evaluation, prose flatness & AI-tell judgment.
4. **`reviser`**: Whole-passage and targeted rewrites preserving "what is alive" (inherits `drafter` chain if unconfigured).
5. **`extractor`**: Strict structured JSON extraction of Candidate Facts, temporal state transitions, Promise updates, Chapter Cards, and edit-learning lessons.
6. **`embedding`**: Optional vector embeddings for Neo4j HNSW indexes (`disabled` allowed; falls back cleanly to Graph + Full-Text).

Resolution order for any node call:
`Project per-node override` → `Project slot override` → `Global per-node override` → `Global slot Fallback Chain`.

### 5.3 Fallback Triggers, Circuit Breaker & Context Re-Packing
For every call, `ModelRouter` walks the resolved Fallback Chain:
1. **Skip open circuits**: Targets that failed repeatedly (e.g., 3 consecutive transport/5xx/connection-refused failures) enter a short configurable cooldown (default 60s; half-open probe after cooldown).
2. **Failure categories that advance to the next target**:
   - **Transport / Provider errors**: Connection refused (e.g., Ollama/LMStudio not running), timeout, HTTP 429 rate limit (after brief jittered retry on same target), HTTP 5xx, invalid model/quota error.
   - **Structured-output schema exhaustion**: Pydantic validation fails after N repair attempts (default 2) on `extractor`/`critic`/`planner` structured calls.
   - **Content / safety refusal**: Provider finish reason (`content_filter`, `SAFETY`, `PROHIBITED_CONTENT`, `refusal`) or refusal classifier on empty/apologetic meta-responses during creative fiction calls.
3. **Automatic Context Re-Packing on Fallback**: Every target in a Fallback Chain declares its `context_window` (auto-populated from provider metadata or user-overridden). Before calling a fallback target, `ModelRouter` passes the target's token budget back to `ContextPacker.pack(budget)` so falling back from a 200k cloud model to a 32k local Ollama/LMStudio model trims Tier 3 recall cleanly instead of crashing or silently truncating the Rough Draft.
4. **Full Transparency**: Every attempt and fallback transition emits an SSE `model.fallback` event, writes an `llm_events` record in SQLite, and attaches structured span metadata to the active Langfuse trace when observability is enabled.

### 5.4 Observability (Optional Langfuse v3)
`novelcraft.observability` integrates **Langfuse v3** (`ADR-0007`) cleanly with zero overhead when unconfigured:
- **Activation**: Enabled automatically when `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` are provided via `.env` or the Settings UI (works with `--profile langfuse`, an existing self-hosted Langfuse server, or Langfuse Cloud); degrades cleanly to a no-op when unset.
- **Tracing**: Passes `langfuse.langchain.CallbackHandler` into every LangGraph invocation (`config={"callbacks": [...]}`) with `thread_id` mapped to Langfuse `session_id`, plus `@observe` spans around Neo4j temporal/hybrid retrieval, `ContextPacker` budget & fallback re-packing, deterministic checkers, and `ModelRouter` fallback attempts—tagged with `project_id`, `chapter`, `scene`, `slot`, `model`, and `fallback_reason`.
- **Scores**: Pushes Langfuse **Scores** per trace for deterministic habit density, critique Finding counts, human outcome (`accepted`, `accepted_with_edits`, `rejected`), and `tests/evals/` smoke evaluations.
- **Prompts stay in Git**: System prompts and Craft Checks remain versioned in the repo / Craft Registry so offline writing never depends on Langfuse availability.
- **Non-blocking**: Trace export failures are logged and swallowed so an unreachable Langfuse server never blocks drafting or Canon commits.

---

## 6. Model-Aware Context Packing (`ContextPacker`)

To keep 50–200+ chapter stories consistent across both massive cloud context windows and compact local models, `ContextPacker` assembles prompts in three priority tiers given a target `max_input_tokens`:

1. **Tier 1 — Pinned (Never dropped, reserved budget)**:
   - Active Scene Rough Draft / beats & optional Scene Brief.
   - Active `VoiceProfile` (Voice Sheet + confirmed `VoiceRule`s + `vocab.md`).
   - POV Character's point-in-time sheet & active `StateAssertion`s as of `previous_scene`.
   - Immediate previous Scene(s) in full (configurable sliding window, default last 1–2 scenes; current chapter scenes prioritized).
   - Applicable Craft Checks for the current stage (excluding active `DeliberateOverride`s).
2. **Tier 2 — Structured Graph Subgraph (Priority trimmed only if extreme)**:
   - Characters, Locations, Factions, Items, and WorldRules explicitly tagged in the beat or mentioned via entity matcher, along with their active point-in-time `StateAssertion`s and relationships as of `global_seq`.
   - Open and advancing `Promise`s relevant to the current Chapter or overdue beyond threshold.
3. **Tier 3 — Budget-Filled Recall (Dynamically scaled to remaining token budget)**:
   - Relevant `StyleSample` exemplars (2–3 max, matched by scene mood tags + vector similarity, explicitly wrapped with *"match cadence and texture; never reuse sentences"*).
   - Earlier `Chapter Card`s (recent chapters first, then entity-linked chapters).
   - Vector + Lucene full-text distant callbacks (past Events/Scenes mentioning overlapping entities or themes).

---

## 7. LangGraph Specialist Workflows (Full Story Lifecycle)

All workflows share `GraphRuntime` (Neo4j repo, `ModelRouter`, `ContextPacker`, Craft Registry, Markdown/Git sync, SQLite checkpointer).

### 7.1 Deterministic Project Inspector (`story-next`)
Ported from `fiction-craft-skills`'s `inspect.py` and extended with Neo4j state. Runs with **zero LLM calls** and inspects:
- Missing onboarding/Voice Sheet/Spec/Beats.
- Unresolved external Markdown edits (hash mismatches).
- Drafts awaiting human review or `needs_continuity_check` Continuity Flags.
- Pending Candidate Facts or unlearned writer edits.
- Overdue open Promises & stale Chapter Cards.
Returns a prioritized next-action recommendation card in the UI.

### 7.2 `scene_pipeline` (Core Rough-Draft → Accepted Scene Loop)
State: `ScenePipelineState` (project_id, chapter_id, scene_id, rough_draft, mode [`full`\|`quick`], ownership_preset, scene_brief, draft_text, deterministic_report, critique_findings, alive_elements, revision_count, human_decision, edited_text, candidate_facts, contradictions, style_lessons, commit_result).

```mermaid
flowchart LR
    A[assemble_context] --> B[plan_scene_brief]
    B --> C[draft_scene]
    C --> D[run_deterministic_checks]
    D --> E[critique_scene]
    E -->|"revise==ai & major findings & pass < max"| F[auto_revise]
    F --> D
    E -->|"pass ok or revise==writer or max passes"| G(("interrupt()\nHuman Review"))
    G -->|"request revision / redraft"| F
    G -->|"accept (with optional edits)"| H[extract_kb_updates]
    H -->|"major facts or contradictions or !auto_approve_minor"| I(("interrupt()\nKB Approval"))
    H -->|"minor only & auto_approve_minor"| J[commit_scene]
    I -->|"approve / edit / reject"| J
```

Key node behaviors:
1. **`assemble_context`**: Loads Neo4j temporal subgraph, Voice Profile, recent scenes/cards, and applicable `story-draft` Craft Checks.
2. **`plan_scene_brief`** (`planner`): Produces the living `Scene Brief` (POV want, dread, blind spot, sensory anchor, word allocation, Promises touched). Skipped in `quick` mode or when writer supplied explicit scene-level beats.
3. **`draft_scene`** (`drafter`): Streams prose grounded inside POV, honoring Voice Sheet, Learned Style Rules, and mood-matched Style Exemplars. (If `draft == writer`, this node is bypassed and the writer's prose enters directly at step 4!)
4. **`run_deterministic_checks`** (pure Python): Runs ported `habits.py` (comparisons, negative narration, body reports, hedges with line numbers), `check_text.py`, `vocab.md` avoided-term scan, and word-count check.
5. **`critique_scene`** (`critic`): Evaluates continuity against Neo4j point-in-time state, compiled `story-check` Craft Checks (respecting `DeliberateOverride`s), and prose flatness / `prose-ai-tells`. Outputs structured `Finding`s.
6. **`auto_revise`** (`reviser`): When `revise == ai` and blocking/major findings exist (up to `max_auto_revisions`, default 2), first extracts **"what is alive"** (sharp lines, humor, exact details to protect), rewrites flat passages whole rather than word-swapping, and loops back to `run_deterministic_checks`.
7. **`human_review_interrupt`** (`interrupt()`): Saves a `delivered_snapshots` copy of the AI draft. Writer can:
   - Edit the prose directly in the editor,
   - Send plain-language revision notes back to `auto_revise` (or re-draft),
   - Or click **Accept Scene**.
8. **`extract_kb_updates`** (`extractor` + deterministic diff):
   - Extracts Candidate Facts (new/updated entities, relationships, temporal `StateAssertion`s, `Event`s, `Promise` status changes, and detected Canon contradictions), tagged `major` vs. `minor`, filtering out any match in `RejectedFact`.
   - If the scene was **previously accepted** (re-edit/retcon), diffs old facts with `source_scene_id == scene.id` against new extractions to produce a reconciliation plan (add / modify / remove sole-source facts) + list of affected downstream Scenes/Chapters.
   - If the writer edited the AI-delivered prose before accepting, runs `diff.py` and optionally proposes candidate `Learned Style Rule`s.
9. **`human_kb_approval_interrupt`** (`interrupt()`): Presents grouped `major` facts, contradictions, removals (on re-edit), `minor` facts, and proposed style lessons. Writer approves, tweaks, or rejects each item. (Bypassed automatically only when `auto_approve_minor == True` and there are zero `major` items, contradictions, or removals.)
10. **`commit_scene`**: Transactionally writes approved nodes/edges/state transitions + embeddings into Neo4j, persists `RejectedFact`s, sets `needs_continuity_check = True` on downstream Scenes/Chapters affected by a retcon, updates Scene/Chapter Markdown files and affected `kb/*.md` files, refreshes SHA-256 sync hashes, rebuilds the Chapter Card, and runs optional Git auto-commit.

### 7.3 `chapter_review`
- Assembles all ordered Scenes of a Chapter into `work/drafts/chapter-<N>-<slug>.md` (with clean scene separators).
- Runs chapter-wide deterministic checks + `critic` review across scene transitions, chapter pacing (`scene.sequel.*`, `plot.progress.*`), and Promise advancement (`work/spec/promise-ledger.md`).
- Rebuilds `work/cards/<NNN>-<slug>.md` keyed by content hash.

### 7.4 `planning`
- Interactive + structured graph (`planner`) for:
  - **Book Spec** (`work/spec/story-spec.md`): Big-P plot, promises, arcs, stakes, scale.
  - **Promise Ledger** (`work/spec/promise-ledger.md` + Neo4j `Promise` nodes): planting, advancing, paying off, flagging oldest open Promise.
  - **Chapter & Scene Beats** (`work/beats/<NNN>-<slug>.md`): ordered Scene breakdown, facts to check (linked to Neo4j entities), and applied Craft Checks (`story-plan/beats`).
- Respects `plan == writer` (coaches and checks writer's outline) vs. `plan == ai` (drafts spec/beats and pauses at `interrupt()` for approval before saving).

### 7.5 `interactive_lab` (Conversational Lifecycle Labs)
A single clean conversational LangGraph graph parameterized by `lab_kind`, with SQLite thread memory, Neo4j context injection, and an explicit `interrupt()` proposal gate before saving any artifact:
- **`develop`**: Relentless premise grilling (`story-develop` Craft Checks), turning raw ideas into settled premise decisions.
- **`worldbuild`**: Rules lab (`story-worldbuild`) building a structured `WorldRule` ability table (costs, limits, counters) and running an explicit **exploit hunt** & what-if stress test.
- **`cast`**: Character build sheets (`story-cast`) with wants, needs, three scales (proactive/relatable/capable), flaws/restrictions/limitations, voice notes, opposition plans, and relationship graph preview.
- **`voice`**: Viewpoint/tense/distance chooser (`story-voice`) that generates original ~300-word demo passages from the writer's actual story using `drafter`, supports blending, and saves the approved Voice Sheet + anchor `StyleSample`.
- **`steer`**: Accepts plain-language direction changes (*"darker"*, *"slower"*, *"make Naomi colder"*) (`story-steer`), produces numbered patches with downstream impact and cost, applies approved patches to Spec/Beats/KB, and sets `needs_continuity_check` Continuity Flags on affected Chapters/Scenes.
- **`learn`**: Read-only craft coaching (`story-learn`) explaining a single craft framework with examples and a short exercise on the writer's material; writes nothing.

### 7.6 `adopt_sync` (Import & External Markdown Reconciliation)
- **Adopt existing project**: Ported from `story-adopt/adopt.py`. Scans an existing folder (`.md`, `.docx`, `.xlsx`, or existing `fiction-craft-skills` repo like *The Revolution Will Not Be Televised*), preserves all originals untouched, writes `work/adopt/provenance.md`, parses `AGENTS.md` settings, `kb/`, `work/spec/`, `work/beats/`, and `work/drafts/`, and uses `extractor` to propose initial Neo4j graph nodes/edges at an `interrupt()` approval gate.
- **External Markdown Sync**: Compares current SHA-256 hashes of `kb/` and `work/` files against `sync_hashes` in SQLite. When the writer hand-edits files externally, surfaces a "Sync Changed Files" preview that extracts candidate Neo4j diffs and commits only after confirmation.

### 7.7 `edit_learning` & `continue`
- **`edit_learning`**: Triggered either automatically when the writer edits an AI Scene before accepting or explicitly after handoff (`story-edits`). Diffs delivered snapshot vs. current Markdown via `diff.py`, classifies edits, asks only about unexplained changes, proposes `VoiceRule`s (requiring confirmation or multi-edit pattern evidence), records declined lessons as `rejected`, lets the writer star standout paragraphs as `StyleSample` exemplars, and deletes the delivered snapshot.
- **`continue`**: Serial continuation workflow (`story-continue`) that reads open Promises, recent Chapter Cards, and the last full Chapter(s) from Neo4j + disk, proposes 2–3 concrete next-chapter/scene directions with trade-offs, and hands off to `planning` or `scene_pipeline`.

---

## 8. Craft Registry & Deterministic Checkers

- **Vendored Registry (`src/novelcraft/craft/registry/`)**: Structured YAML/JSON files containing all 62 craft frameworks, stable Check IDs (e.g., `plot.ppp.02`, `plot.tryfail.01`, `scene.sequel.01`, `prose.craft.01`, `prose.tells.01`), stage-to-check mappings (matching `fiction-craft-skills/scripts/check-map.txt`), `prose-craft` principles, and `prose-ai-tells` patterns (`ADR-0006`).
- **Maintainer Sync Script (`scripts/sync_craft_registry.py`)**: Reads a local `fiction-craft-skills` checkout, compiles checks and frameworks into the vendored registry, and validates schema integrity.
- **Deliberate Overrides**: Any Craft Check can be marked as a `DeliberateOverride` (at Project, Chapter, or Scene scope with a short reason) so `critic` and `planning` treat it as intentional rather than a Finding.
- **Deterministic Python Checkers (Zero LLM cost)**:
  - `habits.py`: Counts measurable prose habits (comparisons/similes, "did not" narration, body-part emotion reports, hedges/qualifiers, filter verbs) with exact line numbers and density thresholds.
  - `check_text.py`: Checks `vocab.md` avoided terms, canonical spelling/aliases, dangling status markers, and structural formatting.
  - `cards.py`: Builds/validates Chapter Cards with SHA-256 staleness tracking.
  - `diff.py`: Computes structured paragraph/sentence edit classifications between AI-delivered and human-edited prose.
  - `adopt.py`: Pure-stdlib `.docx`, `.xlsx`, and Markdown readers with source-hash provenance.

---

## 9. HTTP/SSE API & Web UI Specification

### 9.1 FastAPI Endpoints (Summary)
- **Projects**: `GET/POST /api/projects`, `POST /api/projects/attach`, `GET/PATCH/DELETE /api/projects/{id}`, `GET /api/projects/{id}/next` (`story-next`), `POST /api/projects/{id}/sync/scan`, `POST /api/projects/{id}/sync/apply`.
- **Manuscript**: `GET/POST /api/projects/{id}/chapters`, `GET/POST/PATCH /api/projects/{id}/chapters/{ch}/scenes`, `POST /api/projects/{id}/chapters/{ch}/assemble`, `GET/PUT /api/projects/{id}/files/{rel_path}`.
- **Workflow Runs & Streaming**:
  - `POST /api/projects/{id}/runs/{graph_name}` → starts an async LangGraph run, returns `{run_id, thread_id}`.
  - `GET /api/runs/{run_id}/stream` → **SSE stream** emitting typed events: `node.start`, `node.end`, `token`, `model.fallback`, `checks.deterministic`, `critique.findings`, `interrupt.required`, `run.completed`, `run.error`, `run.cancelled`.
  - `POST /api/runs/{run_id}/resume` → submits human review or KB approval decision to resume an `interrupt()` checkpoint.
  - `POST /api/runs/{run_id}/cancel` → cancels active task cleanly.
  - `GET /api/runs/{run_id}` → fetches full state + event history for seamless browser-refresh reconnection.
- **Knowledge Base & Style**: `GET/POST/PATCH/DELETE /api/projects/{id}/kb/entities`, `GET /api/projects/{id}/kb/graph` (subgraph JSON for visualizer), `GET /api/projects/{id}/kb/continuity?scene_seq=N`, `GET/PATCH /api/projects/{id}/promises`, `GET/PATCH /api/projects/{id}/voice` (Voice Sheet, `VoiceRule`s, `StyleSample`s), `GET/POST/DELETE /api/projects/{id}/overrides`.
- **Providers, Routing & Observability**: `GET/POST/PATCH/DELETE /api/providers`, `POST /api/providers/{id}/test` (connection test + Ollama/LMStudio/OpenAI-compat model discovery), `GET/PUT /api/model-slots`, `GET/PUT /api/observability/langfuse` & `POST /api/observability/langfuse/test`, `GET /api/telemetry/runs` (including deep-link `langfuse_trace_url` when enabled).

### 9.2 Web UI Views (React + TypeScript + Vite + Tailwind + shadcn/ui)
1. **Writing Studio** (default view):
   - *Left rail*: Chapter/Scene tree (with status badges & `needs_continuity_check` Continuity Flags) + `story-next` action card.
   - *Center*: Distraction-free Markdown Scene editor, Rough Draft / Scene Brief collapsible header, live LangGraph step/model/fallback status bar, side-by-side Diff & Critique/Habit-Counter drawer, and the two-tier KB Approval modal on Scene acceptance.
   - *Right rail*: Live contextual Neo4j Inspector showing POV state/knowledge as of this Scene, tagged entities, open Promises, and retrieved Style Exemplars.
2. **Interactive Labs**: Dedicated tabbed workspace for `Develop`, `Worldbuild` (with live Ability Table + Exploit Hunt panel), `Cast` (character build sheet preview), `Voice` (side-by-side 300-word demo passage comparator), `Steer` (patch impact preview), and `Learn`.
3. **Spec & Beats Board**: Book Spec editor, Chapter/Scene beat cards with drag-to-reorder and applied Craft Check badges.
4. **Promise Ledger**: Filterable table of all Promises (`planned` / `planted` / `advancing` / `paid` / `dropped`) with oldest-open highlight and scene links.
5. **Story Bible & Graph Explorer**: Interactive Neo4j graph visualizer (React Flow / Cytoscape) + entity detail editor + time-slider (`as of Scene N`) + Rejected Facts & Deliberate Overrides lists.
6. **Settings**: Ownership Presets, Provider Credentials & Local Discovery (`Test & Fetch Models`, with Docker `host.docker.internal` presets for Ollama/LMStudio), visual drag-to-order Model Slot Fallback Chains + per-node overrides, DozerDB connection status (showing `database` vs. `property` isolation mode), Optional Langfuse v3 Observability config & connection test (with trace links in Run Telemetry), and Markdown/Git Sync panel.

---

## 10. Deployment, Security & Testing

### 10.1 Docker-First & Local Dev Deployment
- **Default `docker compose up`**: Starts two lightweight containers ready at `http://localhost:8000`:
  - **`novelcraft`**: Multi-stage `Dockerfile` (builds React `frontend/dist` + Python 3.12 `uv` FastAPI/LangGraph backend), configured with `extra_hosts: ["host.docker.internal:host-gateway"]` so host-side Ollama (`http://host.docker.internal:11434`) and LMStudio (`http://host.docker.internal:1234/v1`) work out of the box, bind-mounting `${NOVELCRAFT_PROJECTS_DIR:-./projects}:/projects` (extensible via `docker-compose.override.yml` for additional host folders like Google Drive) and persisting SQLite/config in `/data/novelcraft`.
  - **`dozerdb`**: `graphstack/dozerdb` (Neo4j Community + open-source multi-database plugin) on ports `7474` / `7687` with persistent named volumes.
- **Optional Self-Hosted Langfuse (`docker compose --profile langfuse up`)**: Spins up the Langfuse v3 stack (web, worker, Postgres, ClickHouse, Redis, MinIO) pre-wired to `novelcraft` over internal Docker networking (`http://langfuse-web:3000`). Alternatively, point `LANGFUSE_BASE_URL` in `.env` or Settings UI to an existing self-hosted Langfuse instance or Langfuse Cloud with zero extra containers.
- **Local Dev (native host)**: `docker compose up -d dozerdb`, `uv run novelcraft serve --reload` (backend), `pnpm dev` (frontend).
- **License**: Apache License 2.0 (matching `fiction-craft-skills`, with proper `NOTICE` attribution).

### 10.2 Security & Secret Hygiene
- API keys stored exclusively in environment variables or app-local `~/.novelcraft/` config (never written to story folders, never echoed unmasked in API responses or logs).
- Local-only binding (`127.0.0.1:8000`) by default; CORS locked to configured dev origin.
- Project folder file operations strictly jailed within the Project's `root_path` to prevent path traversal.

### 10.3 Three-Tier Testing Strategy
1. **Unit & Graph Tests (`tests/unit/`, `pytest`)**: Zero external API calls using deterministic fake LLM/embedding adapters. Verifies `ModelRouter` fallback across all failure modes (429, timeout, 5xx, schema exhaustion, refusal, circuit breaker), `ContextPacker` dynamic re-packing on smaller fallback windows, all LangGraph `interrupt()` pause/resume paths, deterministic checkers (`habits`, `check_text`, `cards`, `diff`, `adopt`), `AGENTS.md` settings parsing, and content-hash sync.
2. **DozerDB / Neo4j Integration Tests (`tests/integration/`, `pytest -m neo4j`)**: Runs against Docker DozerDB (and tests both `database` mode and forced `property` fallback mode). Verifies temporal `StateAssertion` point-in-time queries, `source_scene_id` provenance diffing & rollback on Scene re-edit, downstream `needs_continuity_check` propagation, HNSW vector + Lucene full-text hybrid search, and `embedding=disabled` graceful degradation.
3. **Frontend & Opt-in Live Evals**: Vitest component/state tests for UI critical paths + opt-in `tests/evals/` live LLM smoke evals verifying end-to-end prose quality, continuity catch rate, and structured extraction accuracy.
