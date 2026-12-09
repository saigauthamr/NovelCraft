# 03 · DozerDB / Neo4j 5.x Knowledge Graph & Provenance Engine

Status: ready-for-agent
Blocked by: 01, 02
Spec: `.scratch/novelcraft-v1/spec.md` (Section 4.2), `docs/adr/0002-dozerdb-database-per-project-with-property-fallback.md`, `docs/adr/0005-scene-first-provenance-and-two-tier-canon-gate.md`

## Goal

Implement the typed Neo4j/DozerDB repository layer supporting automatic `database`-per-project vs. `property`-scoped fallback isolation, temporal continuity queries, native HNSW vector + Lucene full-text hybrid retrieval, and provenance-based rollback on Scene re-edits.

## Scope

- Implement `Neo4jConnectionManager` with startup capability probe: auto-select `database` mode (`CREATE DATABASE nc_<slug> IF NOT EXISTS`) on DozerDB/Enterprise, or `property` mode (`project_id` predicate on every query) on Aura Free/stock Community, with config override for testing both modes.
- Implement idempotent schema bootstrapper: constraints, B-tree indexes (`Scene.global_seq`, `StateAssertion`, `Promise`), Lucene full-text indexes, and Neo4j 5.x HNSW vector indexes (dynamically sized to the configured embedding dimension and skipped cleanly when `embedding` is `disabled`).
- Implement typed CRUD for Story, Chapter, Scene (`NEXT` ordering + `global_seq`), Characters, Locations, Factions, Items, WorldRules, Events, Promises, `VoiceProfile`, `VoiceRule`, `StyleSample`, `RejectedFact`, and `DeliberateOverride`.
- Implement deterministic point-in-time continuity query (`get_state_as_of(scene_seq, entity_ids)`).
- Implement `source_scene_id` provenance reconciliation: compute diff of old vs. new assertions for a re-edited Scene, retract/remove sole-source obsolete facts on approval, and flag downstream Scenes/Chapters referencing modified entities or Promises with `needs_continuity_check = True`.
- Implement hybrid retrieval (Cypher graph traversal + vector cosine search + Lucene full-text search with automatic degradation when embeddings are disabled).

## Acceptance Criteria

- Integration tests (`pytest -m neo4j`) pass against `graphstack/dozerdb` in **both** `database` mode and forced `property` mode.
- Point-in-time queries return distinct states before and after a mid-story state transition (e.g., character acquires an item in Scene 4; Scene 3 query does not show it, Scene 5 query does).
- Re-accepting an edited Scene removes approved obsolete sole-source facts without deleting facts corroborated by other Scenes, and flags affected downstream Scenes.
- Vector + full-text retrieval works with embeddings enabled and degrades cleanly to graph + full-text when `embedding=disabled`.
