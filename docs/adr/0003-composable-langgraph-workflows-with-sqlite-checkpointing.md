# Composable Specialist LangGraph Workflows with SQLite Checkpointing

Status: accepted

NovelCraft structures its full story lifecycle as composable specialist LangGraph graphs (`scene_pipeline`, `chapter_review`, `planning`, `interactive_lab`, `adopt_sync`, `edit_learning`) sharing one runtime (Neo4j KB service, Model Router, Craft Registry, and `langgraph-checkpoint-sqlite`), coordinated by a deterministic project inspector (`story-next`) rather than a monolithic supervisor LLM. Local SQLite stores LangGraph thread checkpoints, run telemetry, and fallback logs so Docker Compose only needs DozerDB.

## Considered Options

- **Single monolithic supervisor graph**: Routes every request through one top-level state machine, making state schemas bloated, human `interrupt()` gates fragile, and per-workflow testing harder.
- **PostgreSQL for LangGraph checkpointing and telemetry**: Production-proven for multi-user cloud deployments, but unnecessary container overhead for a single-user self-hosted tool.
- **Custom Neo4j LangGraph checkpointer**: Avoids SQLite, but pollutes the story knowledge graph with high-churn workflow checkpoint blobs and forfeits official LangGraph checkpointer maintenance.

## Consequences

- Each workflow graph has a narrow, strongly typed state schema, independent unit tests, and clean `interrupt()` pause/resume boundaries over FastAPI SSE.
- Operational run state (SQLite) stays cleanly separated from durable story Canon (DozerDB/Neo4j) and portable prose (Markdown/Git).
