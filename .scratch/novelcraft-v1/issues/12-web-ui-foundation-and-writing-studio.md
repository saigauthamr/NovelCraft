# 12 · Web UI Foundation & Writing Studio

Status: ready-for-agent
Blocked by: 11
Spec: `.scratch/novelcraft-v1/spec.md` (Section 9.2)

## Goal

Scaffold the React + TypeScript + Vite + Tailwind CSS + shadcn/ui frontend and implement the Project launcher/onboarding flow and the primary **Writing Studio** workspace.

## Scope

- Initialize `frontend/` with React, TypeScript, Vite, Tailwind CSS, shadcn/ui components, typed REST client, and resilient SSE streaming hook (handling reconnect, token streaming, fallback toast/status badges, and cancel).
- Implement Project switcher, New Project onboarding wizard (setting Ownership Preset, craft-language level, check-in cadence, workspace path), and Attach/Adopt Existing Folder dialog.
- Implement **Writing Studio** view:
  - **Left rail**: Chapter & Scene tree with status indicators (`draft`, `awaiting_review`, `accepted`, `needs_continuity_check` Continuity Flag) + `story-next` smart action card.
  - **Center workspace**: Collapsible Rough Draft / Scene Brief editor, distraction-free Markdown Scene prose editor, live LangGraph step/model/fallback status strip (with Cancel button), side-by-side Diff & Critique/Habit-Counter drawer (showing deterministic line-numbered habit hits + `Finding`s + "mark as Deliberate Override"), and Chapter Assemble action.
  - **Two-tier KB Approval Modal**: Triggered on Scene acceptance `interrupt()` showing grouped `major` facts, Canon contradictions, retcon removals (with downstream impact warning), `minor` facts, and proposed `Learned Style Rule`s—with approve/edit/reject controls.
  - **Right rail**: Live contextual Neo4j Inspector displaying active POV state/knowledge as of this Scene, linked Story Bible entities, relevant open Promises, and retrieved Style Exemplars.

## Acceptance Criteria

- `pnpm build` produces a static `frontend/dist` bundle served cleanly by FastAPI.
- Vitest component tests cover the SSE hook reconnect/fallback display, KB Approval Modal approve/reject payload submission, and Writing Studio state transitions.
