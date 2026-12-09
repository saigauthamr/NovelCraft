# 02 · Domain Models & Markdown/Git Project Storage

Status: ready-for-agent
Blocked by: 01
Spec: `.scratch/novelcraft-v1/spec.md` (Section 4.1)

## Goal

Define the pure Pydantic domain models aligned with `GLOSSARY.md` and implement the `fiction-craft-skills`-compatible Markdown/Git storage layer with SHA-256 content-hash tracking and optional Git auto-commit.

## Scope

- Implement `novelcraft.domain` models: `Project`, `OwnershipPreset`, `Chapter`, `Scene`, `SceneBrief`, `ChapterCard`, `CandidateFact`, `FactTier`, `RejectedFact`, `StateAssertion`, `Promise`, `VoiceProfile`, `VoiceRule`, `StyleSample`, `Finding`, `DeliberateOverride`, and `ContinuityFlag`.
- Implement `AGENTS.md` `<!-- story-settings:start -->` block parser and updater (preserving surrounding user-written instructions untouched, matching `fiction-craft-skills` `storyblock.py`).
- Implement `novelcraft.storage.markdown`: jailed file reader/writer strictly bounded within `project.root_path`, project scaffolding (`kb/`, `work/`), Chapter & Scene Markdown read/write, and `kb/*.md` + `work/spec/promise-ledger.md` structured read/write.
- Implement SHA-256 hash scanner comparing on-disk `kb/` and `work/` files against SQLite `sync_hashes` to detect external hand-edits.
- Implement optional Git helper (`git_auto_commit`) committing only touched story files under the repo's configured Git identity without mutating untracked user files.

## Acceptance Criteria

- Path-traversal attempts outside `project.root_path` raise a typed error.
- Parsing and round-tripping an existing `fiction-craft-skills` `AGENTS.md` preserves non-settings content byte-for-byte.
- External edits to any tracked Markdown file are reliably flagged by the hash scanner in unit tests.
- Unit tests verify optional Git auto-commit in a temporary Git repo.
