# NovelCraft

NovelCraft is a novel-writing assistant that guides a story across its full lifecycle—from rough idea to revised chapter—while maintaining a structured story bible, writing style, and continuity memory.

## Language

### Story Structure

**Project**:
A single story workspace combining a human-readable Markdown folder on disk with an isolated knowledge graph.
_Avoid_: Book, repo, workspace (when referring to a single story)

**Chapter**:
A numbered narrative container in a Project that holds one or more ordered Scenes and assembles into a single manuscript file.
_Avoid_: Episode, section, installment

**Scene**:
The primary unit of rough-idea drafting, review, acceptance, and continuity commitment inside a Chapter.
_Avoid_: Beat, chunk, passage, segment

**Rough Draft**:
The writer's informal scene idea, notes, or beat outline supplied as input to generate or reshape a Scene.
_Avoid_: Prompt, stub, scratchpad

**Scene Brief**:
A short pre-drafting living plan for a Scene specifying the viewpoint character's immediate want, dread, blind spot, sensory focus, and promises touched.
_Avoid_: Mini-outline, scene prompt

**Chapter Card**:
A short derived summary of a Chapter, keyed by content hash, used to supply long-range context without loading every earlier chapter in full.
_Avoid_: Recap, synopsis, digest

### Canon & Continuity

**Story Bible**:
The structured set of settled facts about a Project's characters, locations, factions, items, world rules, and timeline.
_Avoid_: Lore, wiki, encyclopedia

**Canon**:
Story facts, events, and state transitions that the writer has accepted as true for the Project.
_Avoid_: Memory, truth, ground truth

**Candidate Fact**:
An extracted assertion, entity update, relationship, state transition, or contradiction proposed from an accepted Scene or file sync that has not yet been approved into Canon.
_Avoid_: Pending memory, extracted triple, draft fact

**Fact Tier**:
The review classification of a Candidate Fact—either `major` (plot, canon, character state, or contradiction; always requires explicit approval) or `minor` (incidental detail; eligible for optional auto-approval).
_Avoid_: Severity, priority

**Rejected Fact**:
A Candidate Fact the writer explicitly declined, retained solely so the assistant never proposes it again.
_Avoid_: Ignored fact, deleted fact

**Provenance**:
The record linking every Canon node, edge, or state transition back to the Scene(s) or source document that established it.
_Avoid_: Lineage, audit trail

**Promise**:
A narrative expectation planted for the reader (tracked in the Promise Ledger) as it moves from `planted` through `advancing` to `paid` or `dropped`.
_Avoid_: Plot thread, foreshadowing item, Chekhov's gun

**Continuity Flag**:
A `needs_continuity_check` marker placed on downstream Scenes or Chapters when an earlier accepted Scene is revised and changes referenced Canon.
_Avoid_: Dirty flag, stale warning

### Style & Craft

**Voice Profile**:
The Project's three-layer writing style definition: the Voice Sheet, Learned Style Rules, and Approved Style Exemplars.
_Avoid_: Tone config, persona, style prompt

**Voice Sheet**:
The canonical Markdown and graph description of viewpoint, tense, narrative distance, cadence, humor, and vocabulary rules for a Project.
_Avoid_: Style guide, prose spec

**Learned Style Rule**:
A concise, writer-confirmed prose preference extracted by comparing an AI-delivered Scene against the writer's edits.
_Avoid_: Style lesson, edit heuristic

**Style Exemplar**:
A short approved prose passage tagged by scene mode (such as action, dialogue, quiet sequel, or introspection) retrieved as a stylistic reference during drafting without reusing its sentences.
_Avoid_: Few-shot sample, gold passage

**Craft Check**:
A stable, ID-addressed fiction-craft criterion (such as `plot.ppp.02` or `scene.sequel.01`) applied during planning, drafting, or review.
_Avoid_: Rubric item, lint rule, critique prompt

**Deliberate Override**:
A per-Project record stating that a specific Craft Check is intentionally broken by design and should not be flagged as a defect.
_Avoid_: Suppression, muted rule, exception

**Finding**:
A specific continuity, craft, prose, or deterministic-habit issue identified in a Scene or Chapter during review.
_Avoid_: Bug, warning, comment

### Workflow & Routing

**Ownership Preset**:
The per-Project setting declaring whether the writer or the AI owns planning, drafting, and revising, alongside craft-language depth and check-in cadence.
_Avoid_: Mode, autonomy level, permission level

**Lifecycle Stage**:
One of the Project's end-to-end writing workflows: onboarding, adopt, develop, worldbuild, cast, voice, plan, draft, check, revise, edit-learning, steer, continue, or learn.
_Avoid_: Phase, mode, command

**Model Slot**:
A semantic role (`planner`, `drafter`, `critic`, `reviser`, `extractor`, or `embedding`) mapped to an ordered chain of provider models with automatic fallback.
_Avoid_: Model tier, agent model, LLM profile

**Fallback Chain**:
The ordered list of provider/model targets tried for a Model Slot when a call fails due to transport/rate-limit errors, schema-validation exhaustion, or content refusal.
_Avoid_: Retry policy, backup models
