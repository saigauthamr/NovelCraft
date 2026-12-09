"""Unit tests for Issue 03: DB name validation and in-memory KB contract."""

from __future__ import annotations

import pytest

from novelcraft.domain import EntityRecord, Scene, StateAssertion
from novelcraft.kb import InMemoryKnowledgeBase, Neo4jConnectionManager


def test_validate_db_name_rejects_injection() -> None:
    assert Neo4jConnectionManager.validate_db_name("ncskyisland") == "ncskyisland"
    with pytest.raises(ValueError):
        Neo4jConnectionManager.validate_db_name("nc_bad; DROP DATABASE neo4j")
    with pytest.raises(ValueError):
        Neo4jConnectionManager.validate_db_name("123invalid")


def test_in_memory_temporal_state_and_provenance_rollback() -> None:
    kb = InMemoryKnowledgeBase("proj-test")
    hero = kb.upsert_entity(
        EntityRecord(id="char_jonah", project_id="proj-test", kind="Character", name="Jonah", summary="Protagonist")
    )
    kb.upsert_scene(
        Scene(
            id="sc_1",
            project_id="proj-test",
            chapter_number=1,
            scene_number=1,
            global_seq=1,
            title="Forest Edge",
            pov_character_id=hero.id,
            status="accepted",
            summary="Jonah finds a battered guitar.",
        ),
        featured_entity_ids=[hero.id],
    )
    kb.upsert_scene(
        Scene(
            id="sc_2",
            project_id="proj-test",
            chapter_number=1,
            scene_number=2,
            global_seq=2,
            title="Campfire",
            pov_character_id=hero.id,
            status="accepted",
            summary="Jonah tunes the guitar.",
        ),
        featured_entity_ids=[hero.id],
    )

    sa_loc1 = kb.upsert_state_assertion(
        StateAssertion(
            id="sa_1",
            project_id="proj-test",
            subject_id=hero.id,
            predicate="LOCATION",
            value="Ilex Forest",
            from_scene_seq=1,
            source_scene_id="sc_1",
        )
    )
    sa_guitar = kb.upsert_state_assertion(
        StateAssertion(
            id="sa_2",
            project_id="proj-test",
            subject_id=hero.id,
            predicate="POSSESSES",
            value="Rescued Guitar",
            from_scene_seq=1,
            source_scene_id="sc_1",
        )
    )
    kb.end_prior_assertions(
        subject_id=hero.id, predicate="LOCATION", at_scene_seq=2, superseded_by_scene_id="sc_2"
    )
    kb.upsert_state_assertion(
        StateAssertion(
            id="sa_3",
            project_id="proj-test",
            subject_id=hero.id,
            predicate="LOCATION",
            value="South Gate Camp",
            from_scene_seq=2,
            source_scene_id="sc_2",
        )
    )

    state_at_1 = {a.predicate: a.value for a in kb.get_state_as_of(1, [hero.id])}
    state_at_2 = {a.predicate: a.value for a in kb.get_state_as_of(2, [hero.id])}
    assert state_at_1 == {"LOCATION": "Ilex Forest", "POSSESSES": "Rescued Guitar"}
    assert state_at_2 == {"LOCATION": "South Gate Camp", "POSSESSES": "Rescued Guitar"}
    assert sa_loc1.id == "sa_1"

    # Retcon scene 1: retract guitar possession
    flags = kb.reconcile_scene_provenance(
        scene_id="sc_1",
        scene_seq=1,
        retracted_assertion_ids=[sa_guitar.id],
        affected_entity_ids=[hero.id],
        reason="Guitar removed in Scene 1 retcon",
    )
    assert any(f.target_type == "scene" and f.target_id == "sc_2" for f in flags)
    assert kb.get_scene("sc_2").needs_continuity_check is True
    assert "POSSESSES" not in {a.predicate for a in kb.get_state_as_of(2, [hero.id])}
