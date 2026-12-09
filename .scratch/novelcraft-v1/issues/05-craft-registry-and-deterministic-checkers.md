# 05 · Vendored Craft Registry & Ported Deterministic Checkers

Status: ready-for-agent
Blocked by: 02
Spec: `.scratch/novelcraft-v1/spec.md` (Section 8), `docs/adr/0006-vendored-craft-registry-from-fiction-craft-skills.md`

## Goal

Package the structured Craft Registry derived from `fiction-craft-skills`, add the maintainer sync script, and port the zero-LLM deterministic checkers and project inspector into `novelcraft.craft`.

## Scope

- Create structured YAML/JSON Craft Registry under `src/novelcraft/craft/registry/` covering the 62 craft frameworks, stable Check IDs, stage-to-check mappings (matching `check-map.txt`), `prose-craft` principles, and `prose-ai-tells` patterns.
- Write `scripts/sync_craft_registry.py` to compile/refresh the vendored registry from a local `fiction-craft-skills` checkout and validate all Check ID cross-references.
- Implement `CraftRegistry` service with stage lookup, craft-language depth formatting (`none` / `plain` / `full`), and per-Project/Chapter/Scene `DeliberateOverride` filtering.
- Port and unit-test deterministic checkers:
  - `habits.py`: prose habit counts (comparisons, negative narration, body reports, hedges, filter verbs) with line numbers.
  - `check_text.py`: `vocab.md` avoided-term scan, canonical alias checks, dangling status marker checks.
  - `cards.py`: Chapter Card builder, parser, and SHA-256 staleness detector.
  - `diff.py`: delivered-vs-edited Scene/Chapter diff classification for edit-learning.
  - `adopt.py`: stdlib-only `.md`, `.docx`, `.xlsx`, and `fiction-craft-skills` repo scanner & provenance writer.
  - `inspector.py`: zero-LLM `story-next` project state inspector and prioritized next-action recommender.

## Acceptance Criteria

- NovelCraft runs completely standalone with zero runtime dependency on an external `fiction-craft-skills` repo.
- `scripts/sync_craft_registry.py --check` validates registry integrity cleanly.
- Unit tests cover every deterministic checker (`habits`, `check_text`, `cards`, `diff`, `adopt`, `inspector`), including `DeliberateOverride` filtering and `.docx`/`.xlsx` fixture parsing.
