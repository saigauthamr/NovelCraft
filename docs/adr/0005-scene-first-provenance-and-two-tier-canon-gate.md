# Scene-First Provenance and Two-Tier Canon Approval Gate

Status: accepted

Scenes are first-class units ordered inside Chapters: each accepted Scene commits to Neo4j immediately so subsequent Scenes in the same Chapter see updated character states, knowledge, and Promises, while accepted Scenes assemble cleanly into `work/drafts/chapter-N-*.md`. Every Canon fact, relationship, and state transition in Neo4j carries `source_scene_id` Provenance, and all extracted Candidate Facts pass a two-tier approval gate (`major` vs. `minor`, plus detected contradictions) before writing to Neo4j or `kb/`, with optional per-Project auto-approval of `minor` facts and permanent memory of Rejected Facts.

## Considered Options

- **Chapter-only drafting and commit**: Matches chapter-file layout directly, but degrades LLM prose quality on long chapters and delays continuity updates across multi-scene chapters.
- **Auto-commit extracted facts immediately on Scene acceptance**: Faster UX, but allows silent extraction hallucinations to accumulate and poison Canon across a 50-chapter novel.
- **Full-book re-extraction when an earlier Scene is revised**: Guarantees global consistency, but is prohibitively slow and expensive on long serials.

## Consequences

- Re-accepting a previously accepted Scene diffs old vs. new Candidate Facts sourced from that Scene, removes sole-source facts the user confirms as obsolete, and marks affected downstream Scenes/Chapters with a `needs_continuity_check` Continuity Flag without silently rewriting them.
- Scene-level `interrupt()` gates add one lightweight confirmation step after accepting prose, mitigated by the optional `auto_approve_minor` toggle when no `major` facts or contradictions are present.
