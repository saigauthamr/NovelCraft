"""Unit tests for Issue 06: 3-tier model-aware ContextPacker & fallback re-packing."""

from __future__ import annotations

from pathlib import Path

from novelcraft.context import ContextPacker
from novelcraft.craft import CraftRegistry
from novelcraft.domain import (
    Chapter,
    EntityRecord,
    Promise,
    Scene,
    StateAssertion,
    StyleSample,
    VoiceProfile,
    VoiceRule,
)
from novelcraft.kb import InMemoryKnowledgeBase
from novelcraft.storage.markdown import MarkdownProjectStore


def test_context_packer_trims_tier3_on_smaller_fallback_window(tmp_path: Path) -> None:
    md_store = MarkdownProjectStore(tmp_path / "story")
    md_store.scaffold("Long Serial")

    kb = InMemoryKnowledgeBase("p1")
    hero = kb.upsert_entity(
        EntityRecord(id="char_1", project_id="p1", kind="Character", name="Jonah", summary="Protagonist guitarist.")
    )
    kb.upsert_state_assertion(
        StateAssertion(
            id="sa_1",
            project_id="p1",
            subject_id=hero.id,
            predicate="LOCATION",
            value="Goldenrod Docks",
            from_scene_seq=1,
            source_scene_id="sc_1",
        )
    )
    kb.upsert_voice_profile(VoiceProfile(project_id="p1", pov="close third", tense="past", tone="dry humor"))
    kb.upsert_voice_rule(VoiceRule(project_id="p1", rule_text="Keep dialogue sharp and unsentimental.", status="confirmed"))

    # Add big Tier 3 style samples and many historical chapter cards
    for i in range(1, 35):
        kb.upsert_chapter(
            Chapter(
                project_id="p1",
                number=i,
                title=f"Chapter {i}",
                card_summary=(f"In chapter {i}, Jonah traversed the docks and trained with his team. " * 25),
            )
        )
    for i in range(3):
        kb.upsert_style_sample(
            StyleSample(
                project_id="p1",
                title=f"Exemplar {i}",
                mood_tags=["action"],
                excerpt=("Salt spray stung his knuckles as he gripped the rail. " * 60),
            )
        )
    kb.upsert_promise(Promise(project_id="p1", code="P01", description="Yellow jacket mystery", status="advancing"))

    active_scene = Scene(
        id="sc_35",
        project_id="p1",
        chapter_number=35,
        scene_number=1,
        global_seq=35,
        title="Harbor Clash",
        pov_character_id=hero.id,
        mood_tags=["action"],
    )

    packer = ContextPacker(kb=kb, md_store=md_store, craft_registry=CraftRegistry.load_default())

    # 1. Large cloud window (200k): includes all Tier 3 chapter cards and style exemplars
    large = packer.pack_for_scene(
        scene=active_scene,
        rough_draft="Jonah spots the yellow jacket near Goldenrod Docks.",
        target_context_window=200_000,
    )
    assert large.manifest["trimmed_items"] == []
    assert len(large.manifest["chapter_cards"]) == 34
    assert len(large.manifest["style_samples"]) == 3
    assert "Goldenrod Docks" in large.system_text
    assert "Keep dialogue sharp" in large.system_text

    # 2. Compact local Ollama fallback window (4k): preserves Tier 1 pinned, trims Tier 3 cleanly
    small = packer.pack_for_scene(
        scene=active_scene,
        rough_draft="Jonah spots the yellow jacket near Goldenrod Docks.",
        target_context_window=4_000,
    )
    assert len(small.manifest["trimmed_items"]) > 0
    assert len(small.manifest["chapter_cards"]) < len(large.manifest["chapter_cards"])
    # Tier 1 pinned content (rough draft, voice rule, POV location) ALWAYS survives
    assert "Jonah spots the yellow jacket" in small.user_text
    assert "Keep dialogue sharp" in small.system_text
    assert "Goldenrod Docks" in small.system_text
