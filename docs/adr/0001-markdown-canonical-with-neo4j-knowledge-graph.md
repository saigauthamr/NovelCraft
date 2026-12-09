# Markdown/Git Canonical Prose with Neo4j Structured Knowledge Graph

Status: accepted

NovelCraft stores each Project's prose, specs, beats, and human-readable Story Bible files in a Markdown/Git folder compatible with `fiction-craft-skills` (`kb/`, `work/`), while maintaining a live Neo4j knowledge graph for structured continuity, temporal state, and style retrieval. Accepting a Scene or approving Candidate Facts writes to both Neo4j and the corresponding Markdown files; external hand-edits to Markdown files are detected by content hash and reconciled via an explicit user-confirmed sync rather than a background filesystem watcher.

## Considered Options

- **Neo4j as sole source of truth with read-only Markdown export**: Simplifies write paths, but breaks writers who edit chapters or notes directly in Obsidian, VS Code, or Git, and breaks interoperability with `fiction-craft-skills` repositories.
- **Live filesystem watcher auto-syncing on save**: Keeps the graph constantly fresh, but silently burns LLM extraction tokens on incomplete edits and risks corrupting Canon mid-sentence.

## Consequences

- Every Markdown document managed by NovelCraft tracks its last-synced SHA-256 content hash so external edits are surfaced cleanly without overwriting user changes.
- Writers keep clean Git diffs and full portability of their manuscript and notes even if they stop using NovelCraft.
