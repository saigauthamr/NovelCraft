"""Integration tests for Issue 03 against live DozerDB (both database & property isolation modes)."""

from __future__ import annotations

import os
import time
from uuid import uuid4

import pytest

from novelcraft.domain import (
    Chapter,
    EntityRecord,
    Promise,
    RejectedFact,
    Scene,
    StateAssertion,
    StyleSample,
    VoiceProfile,
    VoiceRule,
)
from novelcraft.kb import KnowledgeBaseRepository, Neo4jConnectionManager

pytestmark = pytest.mark.neo4j


def _wait_for_neo4j(mgr: Neo4jConnectionManager, timeout_s: float = 45.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if mgr.verify_connectivity():
            return True
        time.sleep(1.0)
    return False


@pytest.mark.parametrize("mode", ["database", "property"])
def test_dozerdb_temporal_provenance_and_hybrid_search(mode: str) -> None:
    uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    password = os.environ.get("NEO4J_PASSWORD", "novelcraft_dev_password")

    mgr = Neo4jConnectionManager(uri=uri, user=user, password=password, requested_mode=mode)  # type: ignore[arg-type]
    if not _wait_for_neo4j(mgr, timeout_s=45.0):
        pytest.skip("DozerDB/Neo4j not reachable")

    suffix = uuid4().hex[:8]
    project_id = f"proj_{suffix}"
    db_name = f"nctest{suffix}"
    other_project_id = f"other_{suffix}"
    other_db_name = f"ncother{suffix}"

    repo = KnowledgeBaseRepository(mgr, project_id=project_id, database_name=db_name)
    other_repo = KnowledgeBaseRepository(mgr, project_id=other_project_id, database_name=other_db_name)

    try:
        assert mgr.resolve_isolation_mode() == mode
        repo.bootstrap_schema(embedding_dimensions=4)
        other_repo.bootstrap_schema(embedding_dimensions=4)

        repo.upsert_story(title="Harbor Chronicles", slug=f"harbor-{suffix}")
        repo.upsert_chapter(Chapter(id=f"ch1_{suffix}", project_id=project_id, number=1, title="Arrival"))

        hero = repo.upsert_entity(
            EntityRecord(
                id=f"char_mara_{suffix}",
                project_id=project_id,
                kind="Character",
                name="Mara Vance",
                aliases=["Vance"],
                summary="Smuggler captain navigating foggy harbors.",
                source_scene_ids=[f"sc1_{suffix}"],
            ),
            embedding=[0.9, 0.1, 0.0, 0.0],
        )
        # Put a separate entity in the other project to confirm zero cross-project leakage
        other_repo.upsert_entity(
            EntityRecord(
                id=f"char_leak_{suffix}",
                project_id=other_project_id,
                kind="Character",
                name="Mara Vance",
                summary="Should never leak across projects.",
            ),
            embedding=[0.9, 0.1, 0.0, 0.0],
        )
        assert len(repo.list_entities()) == 1

        # Create Scene 1 & Scene 2
        repo.upsert_scene(
            Scene(
                id=f"sc1_{suffix}",
                project_id=project_id,
                chapter_number=1,
                scene_number=1,
                global_seq=1,
                title="Dockside",
                pov_character_id=hero.id,
                status="accepted",
                summary="Mara hides a brass compass in the boathouse.",
            ),
            summary_embedding=[0.8, 0.2, 0.0, 0.0],
            featured_entity_ids=[hero.id],
        )
        repo.upsert_scene(
            Scene(
                id=f"sc2_{suffix}",
                project_id=project_id,
                chapter_number=1,
                scene_number=2,
                global_seq=2,
                title="Customs Gate",
                pov_character_id=hero.id,
                status="accepted",
                summary="Mara clears customs and boards the ferry.",
            ),
            summary_embedding=[0.1, 0.9, 0.0, 0.0],
            featured_entity_ids=[hero.id],
        )

        # Temporal state assertions
        sa_compass = repo.upsert_state_assertion(
            StateAssertion(
                id=f"sa_compass_{suffix}",
                project_id=project_id,
                subject_id=hero.id,
                predicate="POSSESSES",
                value="Brass Compass",
                from_scene_seq=1,
                source_scene_id=f"sc1_{suffix}",
            )
        )
        repo.upsert_state_assertion(
            StateAssertion(
                id=f"sa_loc1_{suffix}",
                project_id=project_id,
                subject_id=hero.id,
                predicate="LOCATION",
                value="Boathouse",
                from_scene_seq=1,
                source_scene_id=f"sc1_{suffix}",
            )
        )
        repo.end_prior_assertions(
            subject_id=hero.id,
            predicate="LOCATION",
            at_scene_seq=2,
            superseded_by_scene_id=f"sc2_{suffix}",
        )
        repo.upsert_state_assertion(
            StateAssertion(
                id=f"sa_loc2_{suffix}",
                project_id=project_id,
                subject_id=hero.id,
                predicate="LOCATION",
                value="Ferry Deck",
                from_scene_seq=2,
                source_scene_id=f"sc2_{suffix}",
            )
        )

        at_1 = {a.predicate: a.value for a in repo.get_state_as_of(1, [hero.id])}
        at_2 = {a.predicate: a.value for a in repo.get_state_as_of(2, [hero.id])}
        assert at_1 == {"LOCATION": "Boathouse", "POSSESSES": "Brass Compass"}
        assert at_2 == {"LOCATION": "Ferry Deck", "POSSESSES": "Brass Compass"}

        # Provenance rollback on Scene 1 flags Scene 2 + Chapter 1
        flags = repo.reconcile_scene_provenance(
            scene_id=f"sc1_{suffix}",
            scene_seq=1,
            retracted_assertion_ids=[sa_compass.id],
            affected_entity_ids=[hero.id],
            reason="Retconned compass out of Scene 1",
        )
        assert any(f.target_type == "scene" and f.target_id == f"sc2_{suffix}" for f in flags)
        assert repo.get_scene(f"sc2_{suffix}").needs_continuity_check is True
        assert "POSSESSES" not in {a.predicate for a in repo.get_state_as_of(2, [hero.id])}

        # Voice Profile (3 layers), Promise, and RejectedFact
        repo.upsert_voice_profile(VoiceProfile(project_id=project_id, pov="close third", tense="past", tone="dry"))
        repo.upsert_voice_rule(
            VoiceRule(project_id=project_id, rule_text="Avoid filter verbs", status="confirmed", evidence_count=3)
        )
        repo.upsert_style_sample(
            StyleSample(project_id=project_id, title="Fog Opening", mood_tags=["quiet"], excerpt="Salt crusted the cleats."),
            embedding=[0.7, 0.3, 0.0, 0.0],
        )
        vp = repo.get_voice_profile()
        assert vp.tone == "dry" and len(vp.rules) == 1 and len(vp.samples) == 1

        repo.upsert_promise(Promise(project_id=project_id, code="P01", description="Hidden ledger", status="planted"))
        assert len(repo.list_promises()) == 1

        repo.add_rejected_fact(RejectedFact(project_id=project_id, fingerprint="fp123", fact_summary="False rumor"))
        assert "fp123" in repo.list_rejected_fingerprints()

        # Hybrid search (with embedding AND with embedding=None graceful degradation)
        time.sleep(0.8)  # allow Lucene/vector index population
        res_ft = repo.search_hybrid("smuggler harbor", query_embedding=None, limit=5)
        assert any(r["id"] == hero.id for r in res_ft)
        assert all(r["id"] != f"char_leak_{suffix}" for r in res_ft)

        res_hybrid = repo.search_hybrid("smuggler", query_embedding=[0.9, 0.1, 0.0, 0.0], limit=5)
        assert any(r["id"] == hero.id for r in res_hybrid)
        assert all(r["id"] != f"char_leak_{suffix}" for r in res_hybrid)

        # Graph snapshot
        snap = repo.get_graph_snapshot(as_of_scene_seq=2)
        assert len(snap["nodes"]) == 1
    finally:
        repo.purge_project_data()
        other_repo.purge_project_data()
        if mode == "database":
            mgr.drop_project_database(db_name)
            mgr.drop_project_database(other_db_name)
        mgr.close()
