# 06 · Model-Aware ContextPacker & Fallback Re-Packing

Status: ready-for-agent
Blocked by: 03, 04, 05
Spec: `.scratch/novelcraft-v1/spec.md` (Section 6)

## Goal

Implement the tiered, token-budgeted `ContextPacker` that assembles consistent long-novel context from Neo4j and Markdown within any target model's context window—and dynamically re-packs when `ModelRouter` falls back to a smaller-context model.

## Scope

- Implement token estimation (fast tiktoken/heuristic counter with safety margin for output tokens).
- Implement three-tier packing for a target `max_input_tokens`:
  - **Tier 1 (Pinned)**: Active Rough Draft/beat, Scene Brief, `VoiceProfile` (Voice Sheet + confirmed `VoiceRule`s + `vocab.md`), POV Character point-in-time state/knowledge, immediate previous Scene(s) sliding window, and active Craft Checks (minus `DeliberateOverride`s).
  - **Tier 2 (Structured Graph)**: Neo4j point-in-time subgraph for tagged/mentioned Characters, Locations, Factions, Items, and WorldRules + open/advancing Promises relevant to the Chapter.
  - **Tier 3 (Budget-filled Recall)**: Mood-matched `StyleSample` exemplars (max 2–3, wrapped with explicit non-reuse instruction), recent/entity-linked Chapter Cards, and vector/full-text distant callbacks trimmed cleanly to remaining budget.
- Expose a reusable `ContextPacker.for_budget(target_context_window)` builder integrated directly with `ModelRouter`'s fallback re-pack callback.
- Emit structured context-manifest metadata (which entities, promises, cards, and exemplars were included or trimmed) for the Writing Studio right-rail inspector.

## Acceptance Criteria

- Unit tests verify that packing for a 200k-token cloud model includes full Tier 3 recall, while re-packing the same request for a 16k-token local Ollama fallback cleanly trims Tier 3 first while preserving all Tier 1 pinned content.
- Context manifest accurately reports included entities, active `StateAssertion`s, Promises, and Style Exemplars.
