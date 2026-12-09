# Vendored Structured Craft Registry Derived from `fiction-craft-skills`

Status: accepted

NovelCraft bundles a self-contained structured Craft Registry (YAML/JSON check definitions, framework summaries, stage-to-check mappings, `prose-craft` guidance, and `prose-ai-tells` patterns) alongside ported deterministic Python checkers (`habits`, `check_text`, `cards`, `diff`, `adopt` importers), plus a maintainer script (`scripts/sync_craft_registry.py`) to synchronize updates from a local `fiction-craft-skills` checkout.

## Considered Options

- **Git submodule pointing to `fiction-craft-skills` parsed at runtime**: Avoids duplication, but adds submodule friction for self-hosters and forces LangGraph nodes to parse prose-oriented `SKILL.md` files written for general coding agents.
- **Re-authoring craft rubrics independently**: Loses shared Check IDs (`plot.ppp.02`, `scene.sequel.01`), breaking compatibility when opening existing `fiction-craft-skills` story repositories.

## Consequences

- Cloning NovelCraft works completely standalone under Apache 2.0 with zero external repo dependencies.
- Projects imported from `fiction-craft-skills` retain full Check ID continuity and support per-Project Deliberate Overrides cleanly in both the database and Markdown reports.
