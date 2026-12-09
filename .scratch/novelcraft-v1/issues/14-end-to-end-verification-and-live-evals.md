# 14 · End-to-End Verification, Docker App Profile & Live LLM Smoke Evals

Status: ready-for-agent
Blocked by: 11, 12, 13
Spec: `.scratch/novelcraft-v1/spec.md` (Section 10)

## Goal

Add full-stack end-to-end verification tests, verify the Docker-first `docker compose up` and `--profile langfuse` stacks end-to-end, and add the opt-in live LLM smoke evaluation suite (with Langfuse Score reporting) so v1 ships battle-tested.

## Scope

- Verify and harden the multi-stage `Dockerfile` (builds React `frontend/dist` + Python `uv` backend) and `docker-compose.yml`:
  - Default `docker compose up` (`novelcraft` + `dozerdb`, verified serving UI + DozerDB connection on `http://localhost:8000` with `host.docker.internal` host-gateway configured).
  - Optional `docker compose --profile langfuse up` (self-hosted Langfuse v3 stack wired to `novelcraft`).
- Add end-to-end integration test (`tests/integration/test_full_lifecycle.py`) running against real DozerDB with deterministic fake LLMs:
  1. Adopt a multi-chapter `fiction-craft-skills`-layout fixture project.
  2. Plan a new Chapter & two Scenes.
  3. Run `scene_pipeline` on Scene 1 (verify fallback event, review/edit, approve `major`/`minor` facts, reject one fact, verify Neo4j + Markdown + Git commit).
  4. Run `scene_pipeline` on Scene 2 (verify Scene 1's Canon & `VoiceRule` appear in Scene 2's packed context, and the rejected fact is not re-proposed).
  5. Re-edit Scene 1 to retcon a state assertion (verify provenance diff, removal of sole-source fact, and `needs_continuity_check` flag on Scene 2).
  6. Edit a `kb/` file externally on disk (verify hash-drift sync detection and reconciliation).
- Add opt-in `tests/evals/` live LLM smoke evals (skipped by default unless `NOVELCRAFT_RUN_LIVE_EVALS=1`) verifying real-provider drafting, continuity contradiction detection, and structured KB extraction—pushing eval traces & Scores to Langfuse automatically when configured.

## Acceptance Criteria

- Full `pytest tests/unit tests/integration` suite passes against DozerDB, and `pnpm test && pnpm build` passes in `frontend/`.
- `docker compose build && docker compose up -d` starts `novelcraft` + `dozerdb` cleanly and serves the working Web UI on `http://localhost:8000`; `docker compose --profile langfuse config` validates cleanly.
