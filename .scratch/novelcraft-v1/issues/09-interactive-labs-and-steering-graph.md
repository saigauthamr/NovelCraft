# 09 · Interactive Labs & Steering LangGraph Workflow

Status: ready-for-agent
Blocked by: 07
Spec: `.scratch/novelcraft-v1/spec.md` (Section 7.5)

## Goal

Implement the conversational `interactive_lab` LangGraph graph powering the six interactive lifecycle labs: `develop`, `worldbuild`, `cast`, `voice`, `steer`, and `learn`.

## Scope

- Build stateful conversational `interactive_lab` graph backed by SQLite thread memory, Neo4j context injection, and an explicit `interrupt()` proposal gate before mutating any file or Canon node:
  - **`develop`**: Premise interrogation using `story-develop` Craft Checks; records settled premise decisions to `work/spec/` or `work/brainstorm/` on approval.
  - **`worldbuild`**: Rules lab (`story-worldbuild`) constructing a structured `WorldRule` ability table (costs, limits, counters) and running an exploit hunt / what-if stress test; saves approved `WorldRule` nodes + `kb/world/*.md`.
  - **`cast`**: Character build sheet designer (`story-cast`) capturing wants, needs, three scales (proactive/relatable/capable), flaws/restrictions/limitations, opposition plans, and relationships; saves approved `Character` nodes + `kb/characters/*.md`.
  - **`voice`**: Viewpoint/tense/distance chooser (`story-voice`) using `drafter` to generate original ~300-word demo passages from the writer's actual story, supporting blends, and saving the approved `VoiceProfile` (`kb/styles/voice.md`) + anchor `StyleSample` (`kb/samples/`).
  - **`steer`**: Translates plain-language adjustments (*"darker"*, *"slower"*, *"make character X colder"*) into numbered patches with cost/downstream impact (`story-steer`); applies approved patches to Spec/Beats/KB and marks affected Chapters/Scenes with `needs_continuity_check` Continuity Flags.
  - **`learn`**: Read-only craft coaching (`story-learn`) teaching one technique with examples and a short exercise on the writer's story; strictly zero writes.

## Acceptance Criteria

- Mocked-LLM unit tests verify multi-turn conversation checkpointing and explicit proposal-before-write behavior across all six lab modes.
- `learn` mode enforces read-only behavior (zero file or Neo4j mutations).
- `steer` mode sets `needs_continuity_check` on affected downstream Scenes/Chapters upon patch approval.
