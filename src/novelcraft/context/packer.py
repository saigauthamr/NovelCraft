"""Three-tier model-aware context packer for long-form consistency across cloud & local models."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from novelcraft.craft.registry import CraftRegistry
from novelcraft.domain.models import CraftLanguageLevel, EntityRecord, Scene, SceneBrief
from novelcraft.storage.markdown import MarkdownProjectStore

try:
    import tiktoken

    _ENC = tiktoken.get_encoding("cl100k_base")
except Exception:
    _ENC = None


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    if _ENC is not None:
        try:
            return len(_ENC.encode(text))
        except Exception:
            pass
    return max(1, len(text) // 4)


@dataclass
class PackedContext:
    system_text: str
    user_text: str
    budget_tokens: int
    used_tokens: int
    manifest: dict[str, Any] = field(default_factory=dict)

    def to_messages(self) -> list[BaseMessage]:
        return [
            SystemMessage(content=self.system_text),
            HumanMessage(content=self.user_text),
        ]


class ContextPacker:
    """Packs pinned, graph-structured, and semantic recall context into any target model's window."""

    def __init__(
        self,
        *,
        kb: Any,
        md_store: MarkdownProjectStore,
        craft_registry: CraftRegistry,
        recent_scene_window: int = 2,
    ) -> None:
        self.kb = kb
        self.md_store = md_store
        self.craft_registry = craft_registry
        self.recent_scene_window = recent_scene_window

    def _match_entities_in_text(self, text: str, entities: list[EntityRecord]) -> list[EntityRecord]:
        low = text.lower()
        matched: list[EntityRecord] = []
        for ent in entities:
            names = [ent.name, *ent.aliases]
            if any(n.strip() and n.lower().strip() in low for n in names):
                matched.append(ent)
        return matched

    def pack_for_scene(
        self,
        *,
        scene: Scene,
        rough_draft: str,
        stage: str = "story-draft",
        scene_brief: SceneBrief | None = None,
        target_context_window: int = 128_000,
        craft_language: CraftLanguageLevel = "plain",
        query_embedding: list[float] | None = None,
        task_instruction: str = "Turn the rough draft into a vivid, character-grounded full scene.",
    ) -> PackedContext:
        output_reserve = min(4096, max(1024, target_context_window // 4))
        input_budget = max(1500, target_context_window - output_reserve)

        manifest: dict[str, Any] = {
            "budget_tokens": input_budget,
            "pov_character": None,
            "pov_assertions": [],
            "entities": [],
            "promises": [],
            "style_samples": [],
            "chapter_cards": [],
            "distant_callbacks": [],
            "trimmed_items": [],
        }

        prior_seq = max(0, scene.global_seq - 1)
        all_entities = self.kb.list_entities()
        voice = self.kb.get_voice_profile()
        overrides = self.kb.list_deliberate_overrides()

        # ------------------------------------------------------------------ TIER 1: PINNED
        tier1_blocks: list[str] = []

        # Voice Sheet + Confirmed Rules + Vocab
        voice_lines = [
            "## Voice Profile (Pinned)",
            f"- POV: {voice.pov} | Tense: {voice.tense} | Distance: {voice.distance}",
        ]
        if voice.tone:
            voice_lines.append(f"- Tone: {voice.tone}")
        if voice.cadence:
            voice_lines.append(f"- Cadence: {voice.cadence}")
        if voice.sheet_markdown:
            voice_lines.append(voice.sheet_markdown.strip()[:2000])
        confirmed_rules = [r for r in voice.rules if r.status == "confirmed"]
        if confirmed_rules:
            voice_lines.append("### Learned Style Rules")
            voice_lines.extend(f"- {r.rule_text}" for r in confirmed_rules[:20])
        preferred, avoided = self.md_store.read_vocab()
        if preferred or voice.vocab_preferred:
            terms = list(dict.fromkeys([*voice.vocab_preferred, *preferred]))
            voice_lines.append(f"- Preferred terms: {', '.join(terms[:30])}")
        if avoided or voice.vocab_avoided:
            terms = list(dict.fromkeys([*voice.vocab_avoided, *avoided]))
            voice_lines.append(f"- Avoided terms: {', '.join(terms[:30])}")
        tier1_blocks.append("\n".join(voice_lines))

        # POV character & point-in-time state
        pov_entity = next((e for e in all_entities if e.id == scene.pov_character_id), None)
        if pov_entity:
            manifest["pov_character"] = {"id": pov_entity.id, "name": pov_entity.name}
            pov_states = self.kb.get_state_as_of(prior_seq, [pov_entity.id])
            manifest["pov_assertions"] = [a.model_dump() for a in pov_states]
            pov_lines = [f"## POV Character: {pov_entity.name}", pov_entity.summary]
            if pov_states:
                pov_lines.append("### Active State & Knowledge As Of Previous Scene")
                pov_lines.extend(f"- [{a.predicate}] {a.value}" for a in pov_states)
            tier1_blocks.append("\n".join(pov_lines))

        # Craft checks for stage
        checks_text = self.craft_registry.format_checks_for_prompt(
            stage,
            craft_language=craft_language,
            overrides=overrides,
            scene_id=scene.id,
            max_checks=18 if input_budget < 24_000 else 30,
        )
        tier1_blocks.append(f"## Active Craft Checks\n{checks_text}")

        # Immediate previous scene(s) sliding window
        all_scenes = self.kb.list_scenes()
        prior_scenes = [s for s in all_scenes if s.global_seq < scene.global_seq][-self.recent_scene_window :]
        if prior_scenes:
            prev_lines = ["## Immediate Previous Scene(s)"]
            for ps in prior_scenes:
                rel = self.md_store.scene_rel_path(ps.chapter_number, ps.scene_number, ps.title)
                prose_txt = self.md_store.read_text(rel) if self.md_store.exists(rel) else ps.prose or ps.summary
                # Keep full prose on large budgets, cap gracefully on tiny local budgets
                char_cap = 12_000 if input_budget >= 32_000 else 3_500
                prev_lines.append(f"### Ch {ps.chapter_number} Scene {ps.scene_number}: {ps.title}\n{prose_txt[:char_cap]}")
            tier1_blocks.append("\n\n".join(prev_lines))

        # User task payload (always pinned)
        user_parts = [f"# Task\n{task_instruction}", f"## Scene Metadata\nChapter {scene.chapter_number}, Scene {scene.scene_number}: {scene.title}"]
        if scene_brief:
            user_parts.append(
                "## Scene Brief\n"
                f"- POV: {scene_brief.pov_character}\n"
                f"- Want: {scene_brief.want}\n"
                f"- Dread: {scene_brief.dread}\n"
                f"- Blind Spot: {scene_brief.blind_spot}\n"
                f"- Sensory Focus: {scene_brief.sensory_focus}\n"
                f"- Word Budget: ~{scene_brief.word_budget} words"
            )
        user_parts.append(f"## Rough Draft / Beats\n{rough_draft.strip()}")
        user_text = "\n\n".join(user_parts)

        used_tokens = estimate_tokens(user_text) + sum(estimate_tokens(b) for b in tier1_blocks)
        system_blocks = list(tier1_blocks)

        # ------------------------------------------------------------------ TIER 2: STRUCTURED GRAPH
        search_seed = f"{scene.title}\n{rough_draft}\n{scene_brief.want if scene_brief else ''}"
        matched_entities = self._match_entities_in_text(search_seed, all_entities)
        if not matched_entities:
            matched_entities = all_entities[:6]

        matched_ids = [e.id for e in matched_entities]
        graph_states = self.kb.get_state_as_of(prior_seq, matched_ids) if matched_ids else []
        states_by_sub: dict[str, list[str]] = {}
        for sa in graph_states:
            states_by_sub.setdefault(sa.subject_id, []).append(f"[{sa.predicate}] {sa.value}")

        for ent in matched_entities:
            if pov_entity and ent.id == pov_entity.id:
                continue
            ent_lines = [f"- **{ent.name}** ({ent.kind}): {ent.summary}"]
            for st_line in states_by_sub.get(ent.id, []):
                ent_lines.append(f"  - State: {st_line}")
            block = "\n".join(ent_lines)
            cost = estimate_tokens(block)
            if used_tokens + cost <= input_budget:
                if not any(b.startswith("## Story Bible Subgraph") for b in system_blocks):
                    system_blocks.append("## Story Bible Subgraph (Point-in-Time)")
                system_blocks.append(block)
                used_tokens += cost
                manifest["entities"].append({"id": ent.id, "name": ent.name, "kind": ent.kind})
            else:
                manifest["trimmed_items"].append({"tier": 2, "kind": "entity", "name": ent.name})

        # Open Promises
        open_promises = [p for p in self.kb.list_promises() if p.status in ("planted", "advancing")]
        if open_promises:
            p_lines = ["## Open & Advancing Promises"]
            for p in open_promises:
                line = f"- **{p.code}** ({p.status}): {p.description}"
                if used_tokens + estimate_tokens(line) <= input_budget:
                    p_lines.append(line)
                    used_tokens += estimate_tokens(line)
                    manifest["promises"].append({"code": p.code, "status": p.status, "description": p.description})
                else:
                    manifest["trimmed_items"].append({"tier": 2, "kind": "promise", "code": p.code})
            if len(p_lines) > 1:
                system_blocks.append("\n".join(p_lines))

        # ------------------------------------------------------------------ TIER 3: BUDGET-FILLED RECALL
        # 3a. Mood-matched Style Exemplars (max 3)
        target_moods = {m.lower() for m in (scene.mood_tags or (scene_brief.mood_tags if scene_brief else []))}
        samples = list(voice.samples)
        samples.sort(
            key=lambda s: len(target_moods & {m.lower() for m in s.mood_tags}),
            reverse=True,
        )
        added_samples: list[str] = []
        for sample in samples[:3]:
            entry = f"### Style Exemplar: {sample.title} ({', '.join(sample.mood_tags)})\n{sample.excerpt.strip()}"
            cost = estimate_tokens(entry)
            if used_tokens + cost <= input_budget:
                added_samples.append(entry)
                used_tokens += cost
                manifest["style_samples"].append({"id": sample.id, "title": sample.title})
            else:
                manifest["trimmed_items"].append({"tier": 3, "kind": "style_sample", "title": sample.title})
        if added_samples:
            system_blocks.append(
                "## Approved Style Exemplars (Match cadence & texture; NEVER reuse sentences)\n"
                + "\n\n".join(added_samples)
            )

        # 3b. Earlier Chapter Cards
        chapters = [c for c in self.kb.list_chapters() if c.number < scene.chapter_number and c.card_summary]
        chapters.sort(key=lambda c: c.number, reverse=True)
        card_lines: list[str] = []
        for ch in chapters:
            line = f"- **Chapter {ch.number} ({ch.title})**: {ch.card_summary}"
            cost = estimate_tokens(line)
            if used_tokens + cost <= input_budget:
                card_lines.append(line)
                used_tokens += cost
                manifest["chapter_cards"].append({"chapter": ch.number, "title": ch.title})
            else:
                manifest["trimmed_items"].append({"tier": 3, "kind": "chapter_card", "chapter": ch.number})
        if card_lines:
            system_blocks.append("## Earlier Chapter Cards\n" + "\n".join(card_lines))

        # 3c. Hybrid vector/full-text distant callbacks
        callbacks = self.kb.search_hybrid(search_seed[:500], query_embedding=query_embedding, limit=6)
        cb_lines: list[str] = []
        seen_ids = {e["id"] for e in manifest["entities"]}
        if pov_entity:
            seen_ids.add(pov_entity.id)
        for hit in callbacks:
            if hit["id"] in seen_ids or hit["id"] == scene.id:
                continue
            line = f"- [{hit['source']}] **{hit['title']}**: {hit['summary']}"
            cost = estimate_tokens(line)
            if used_tokens + cost <= input_budget:
                cb_lines.append(line)
                used_tokens += cost
                manifest["distant_callbacks"].append({"id": hit["id"], "title": hit["title"], "source": hit["source"]})
            else:
                manifest["trimmed_items"].append({"tier": 3, "kind": "callback", "title": hit["title"]})
        if cb_lines:
            system_blocks.append("## Distant Story Callbacks\n" + "\n".join(cb_lines))

        manifest["used_tokens"] = used_tokens
        return PackedContext(
            system_text="\n\n".join(system_blocks),
            user_text=user_text,
            budget_tokens=input_budget,
            used_tokens=used_tokens,
            manifest=manifest,
        )

    def make_message_builder(
        self,
        *,
        scene: Scene,
        rough_draft: str,
        stage: str = "story-draft",
        scene_brief: SceneBrief | None = None,
        craft_language: CraftLanguageLevel = "plain",
        query_embedding: list[float] | None = None,
        task_instruction: str = "Turn the rough draft into a vivid, character-grounded full scene.",
        manifest_sink: list[dict[str, Any]] | None = None,
    ) -> Callable[[int], list[BaseMessage]]:
        """Return a budget-aware callback suitable for ModelRouter fallback re-packing."""

        def _build(context_window: int) -> list[BaseMessage]:
            packed = self.pack_for_scene(
                scene=scene,
                rough_draft=rough_draft,
                stage=stage,
                scene_brief=scene_brief,
                target_context_window=context_window,
                craft_language=craft_language,
                query_embedding=query_embedding,
                task_instruction=task_instruction,
            )
            if manifest_sink is not None:
                manifest_sink.clear()
                manifest_sink.append(packed.manifest)
            return packed.to_messages()

        return _build
