# DozerDB Database-per-Project Isolation with Single-DB Fallback

Status: accepted

NovelCraft ships `graphstack/dozerdb` (Neo4j Community Edition with open-source multi-database support) in its default Docker Compose stack and isolates each Project in its own Neo4j database (`nc_<slug>`), using Neo4j 5.x's native HNSW vector indexes and Lucene full-text indexes inside the same database instead of adding a separate vector store. When connected to a single-database Neo4j instance (such as Neo4j Aura Free or stock Neo4j Community), the repository layer auto-detects the lack of multi-database capability on startup and falls back to mandatory `project_id` property scoping on all nodes and queries.

## Considered Options

- **Single shared Neo4j Community database with `project_id` scoping only**: Works everywhere, but complicates HNSW vector search (which must post-filter by `project_id`), makes per-story backup/teardown harder, and carries higher cross-project leakage risk.
- **Separate Neo4j container per Project**: Clean physical isolation, but operationally heavy for writers juggling several stories locally.
- **Neo4j plus a separate vector database (Qdrant/Chroma/pgvector)**: Adds a second database server to deploy, back up, and keep transactionally consistent with graph mutations.

## Consequences

- All Cypher execution must go through a typed repository abstraction that binds either the Project's database name (`database` mode) or a `project_id` parameter (`property` mode).
- Embedding generation is optional (`embedding` slot can be `disabled`), in which case retrieval degrades cleanly to Cypher graph traversal plus Lucene full-text search.
