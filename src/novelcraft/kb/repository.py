"""Typed Neo4j / DozerDB knowledge base repository with temporal continuity & provenance."""

from __future__ import annotations

import json
import logging
from typing import Any

from novelcraft.domain.models import (
    Chapter,
    ContinuityFlag,
    DeliberateOverride,
    EntityKind,
    EntityRecord,
    Promise,
    RejectedFact,
    Scene,
    StateAssertion,
    StyleSample,
    VoiceProfile,
    VoiceRule,
)
from novelcraft.kb.connection import Neo4jConnectionManager

logger = logging.getLogger(__name__)

VALID_ENTITY_KINDS: set[str] = {"Character", "Location", "Faction", "Item", "WorldRule", "Event"}

VECTOR_INDEX_SPECS: list[tuple[str, str, str]] = [
    ("kb_scene_vec", "Scene", "summary_embedding"),
    ("kb_character_vec", "Character", "embedding"),
    ("kb_location_vec", "Location", "embedding"),
    ("kb_worldrule_vec", "WorldRule", "embedding"),
    ("kb_event_vec", "Event", "embedding"),
    ("kb_stylesample_vec", "StyleSample", "embedding"),
]


class KnowledgeBaseRepository:
    """Scoped Neo4j repository enforcing per-project isolation in both database and property modes."""

    def __init__(
        self,
        manager: Neo4jConnectionManager,
        project_id: str,
        database_name: str,
    ) -> None:
        self.manager = manager
        self.project_id = project_id
        self.database_name = manager.ensure_project_database(database_name)
        self._vector_dims_ready: int | None = None

    def ensure_vector_indexes(self, dimensions: int) -> None:
        """Idempotently create Neo4j 5.x HNSW vector indexes once embedding dimensions are known."""
        if dimensions <= 0 or self._vector_dims_ready == dimensions:
            return
        with self.manager.session(database=self.database_name) as sess:
            for idx_name, label, prop in VECTOR_INDEX_SPECS:
                try:
                    sess.run(
                        f"""
                        CREATE VECTOR INDEX {idx_name} IF NOT EXISTS
                        FOR (n:{label}) ON (n.{prop})
                        OPTIONS {{indexConfig: {{
                            `vector.dimensions`: {int(dimensions)},
                            `vector.similarity_function`: 'cosine'
                        }}}}
                        """
                    )
                except Exception as exc:
                    logger.warning("Skipping vector index %s: %s", idx_name, exc)
        self._vector_dims_ready = dimensions

    def _run(self, cypher: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        bound = dict(params or {})
        bound["project_id"] = self.project_id
        with self.manager.session(database=self.database_name) as sess:
            return sess.run(cypher, bound).data()

    # ------------------------------------------------------------------ Schema & Indexes
    def bootstrap_schema(self, embedding_dimensions: int | None = None) -> None:
        statements = [
            "CREATE INDEX idx_story_pid IF NOT EXISTS FOR (n:Story) ON (n.project_id, n.id)",
            "CREATE INDEX idx_chapter_pid IF NOT EXISTS FOR (n:Chapter) ON (n.project_id, n.number)",
            "CREATE INDEX idx_scene_seq IF NOT EXISTS FOR (n:Scene) ON (n.project_id, n.global_seq)",
            "CREATE INDEX idx_scene_id IF NOT EXISTS FOR (n:Scene) ON (n.project_id, n.id)",
            "CREATE INDEX idx_char_id IF NOT EXISTS FOR (n:Character) ON (n.project_id, n.id)",
            "CREATE INDEX idx_loc_id IF NOT EXISTS FOR (n:Location) ON (n.project_id, n.id)",
            "CREATE INDEX idx_fac_id IF NOT EXISTS FOR (n:Faction) ON (n.project_id, n.id)",
            "CREATE INDEX idx_item_id IF NOT EXISTS FOR (n:Item) ON (n.project_id, n.id)",
            "CREATE INDEX idx_rule_id IF NOT EXISTS FOR (n:WorldRule) ON (n.project_id, n.id)",
            "CREATE INDEX idx_event_id IF NOT EXISTS FOR (n:Event) ON (n.project_id, n.id)",
            "CREATE INDEX idx_state_range IF NOT EXISTS FOR (n:StateAssertion) ON (n.project_id, n.subject_id, n.from_scene_seq, n.to_scene_seq)",
            "CREATE INDEX idx_promise_status IF NOT EXISTS FOR (n:Promise) ON (n.project_id, n.status)",
            "CREATE INDEX idx_rejected_fp IF NOT EXISTS FOR (n:RejectedFact) ON (n.project_id, n.fingerprint)",
            (
                "CREATE FULLTEXT INDEX kb_entity_fulltext IF NOT EXISTS "
                "FOR (n:Character|Location|Faction|Item|WorldRule|Event) ON EACH [n.name, n.summary]"
            ),
            (
                "CREATE FULLTEXT INDEX kb_scene_fulltext IF NOT EXISTS "
                "FOR (n:Scene) ON EACH [n.title, n.summary]"
            ),
        ]
        with self.manager.session(database=self.database_name) as sess:
            for stmt in statements:
                sess.run(stmt)
        if embedding_dimensions and embedding_dimensions > 0:
            self.ensure_vector_indexes(embedding_dimensions)

    def purge_project_data(self) -> None:
        """Delete all nodes belonging to this project_id (safe in both isolation modes)."""
        self._run("MATCH (n {project_id: $project_id}) DETACH DELETE n")

    # ------------------------------------------------------------------ Story, Chapters, Scenes
    def upsert_story(self, title: str, slug: str, genre: str = "", settings_json: str = "{}") -> None:
        self._run(
            """
            MERGE (s:Story {project_id: $project_id, id: $project_id})
            SET s.title = $title,
                s.slug = $slug,
                s.genre = $genre,
                s.settings_json = $settings_json,
                s.updated_at = datetime()
            """,
            {"title": title, "slug": slug, "genre": genre, "settings_json": settings_json},
        )

    def upsert_chapter(self, chapter: Chapter) -> Chapter:
        self._run(
            """
            MERGE (s:Story {project_id: $project_id, id: $project_id})
            MERGE (c:Chapter {project_id: $project_id, number: $number})
            SET c.id = COALESCE(c.id, $id),
                c.title = $title,
                c.slug = $slug,
                c.status = $status,
                c.card_summary = $card_summary,
                c.content_hash = $content_hash,
                c.needs_continuity_check = $needs_continuity_check
            MERGE (s)-[:HAS_CHAPTER]->(c)
            """,
            {
                "id": chapter.id,
                "number": chapter.number,
                "title": chapter.title,
                "slug": chapter.slug,
                "status": chapter.status,
                "card_summary": chapter.card_summary,
                "content_hash": chapter.content_hash,
                "needs_continuity_check": chapter.needs_continuity_check,
            },
        )
        self._rebuild_chapter_next_chain()
        return chapter

    def _rebuild_chapter_next_chain(self) -> None:
        self._run(
            """
            MATCH (c1:Chapter {project_id: $project_id})-[r:NEXT]->(c2:Chapter {project_id: $project_id})
            DELETE r
            """
        )
        self._run(
            """
            MATCH (c:Chapter {project_id: $project_id})
            WITH c ORDER BY c.number ASC
            WITH collect(c) AS chapters
            UNWIND range(0, size(chapters) - 2) AS i
            WITH chapters[i] AS a, chapters[i + 1] AS b
            MERGE (a)-[:NEXT]->(b)
            """
        )

    def list_chapters(self) -> list[Chapter]:
        rows = self._run(
            """
            MATCH (c:Chapter {project_id: $project_id})
            RETURN c ORDER BY c.number ASC
            """
        )
        return [
            Chapter(
                id=r["c"]["id"],
                project_id=self.project_id,
                number=int(r["c"]["number"]),
                title=r["c"]["title"],
                slug=r["c"].get("slug", ""),
                status=r["c"].get("status", "draft"),
                card_summary=r["c"].get("card_summary", ""),
                content_hash=r["c"].get("content_hash", ""),
                needs_continuity_check=bool(r["c"].get("needs_continuity_check", False)),
            )
            for r in rows
        ]

    def upsert_scene(
        self,
        scene: Scene,
        *,
        summary_embedding: list[float] | None = None,
        featured_entity_ids: list[str] | None = None,
    ) -> Scene:
        self._run(
            """
            MERGE (c:Chapter {project_id: $project_id, number: $chapter_number})
            ON CREATE SET c.id = $ch_fallback_id, c.title = $ch_fallback_title, c.slug = $ch_fallback_slug,
                          c.status = 'draft', c.needs_continuity_check = false
            MERGE (sc:Scene {project_id: $project_id, id: $id})
            SET sc.chapter_number = $chapter_number,
                sc.scene_number = $scene_number,
                sc.global_seq = $global_seq,
                sc.title = $title,
                sc.pov_character_id = $pov_character_id,
                sc.status = $status,
                sc.rough_draft = $rough_draft,
                sc.summary = $summary,
                sc.mood_tags = $mood_tags,
                sc.word_count = $word_count,
                sc.content_hash = $content_hash,
                sc.needs_continuity_check = $needs_continuity_check
            MERGE (c)-[:HAS_SCENE]->(sc)
            """,
            {
                "id": scene.id,
                "chapter_number": scene.chapter_number,
                "scene_number": scene.scene_number,
                "global_seq": scene.global_seq,
                "title": scene.title,
                "pov_character_id": scene.pov_character_id,
                "status": scene.status,
                "rough_draft": scene.rough_draft,
                "summary": scene.summary,
                "mood_tags": scene.mood_tags,
                "word_count": scene.word_count,
                "content_hash": scene.content_hash,
                "needs_continuity_check": scene.needs_continuity_check,
                "ch_fallback_id": f"ch_{scene.chapter_number}",
                "ch_fallback_title": f"Chapter {scene.chapter_number}",
                "ch_fallback_slug": f"chapter-{scene.chapter_number}",
            },
        )
        if summary_embedding is not None:
            self.ensure_vector_indexes(len(summary_embedding))
            self._run(
                "MATCH (sc:Scene {project_id: $project_id, id: $id}) SET sc.summary_embedding = $vec",
                {"id": scene.id, "vec": summary_embedding},
            )
        if scene.pov_character_id:
            self._run(
                """
                MATCH (sc:Scene {project_id: $project_id, id: $id})
                OPTIONAL MATCH (sc)-[old:POV]->()
                DELETE old
                WITH sc
                MATCH (ch:Character {project_id: $project_id, id: $pov_id})
                MERGE (sc)-[:POV]->(ch)
                """,
                {"id": scene.id, "pov_id": scene.pov_character_id},
            )
        if featured_entity_ids:
            self._run(
                """
                MATCH (sc:Scene {project_id: $project_id, id: $id})
                UNWIND $eids AS eid
                MATCH (e {project_id: $project_id, id: eid})
                MERGE (sc)-[:FEATURES]->(e)
                """,
                {"id": scene.id, "eids": featured_entity_ids},
            )
        self._rebuild_scene_next_chain()
        return scene

    def _rebuild_scene_next_chain(self) -> None:
        self._run(
            "MATCH (:Scene {project_id: $project_id})-[r:NEXT]->(:Scene {project_id: $project_id}) DELETE r"
        )
        self._run(
            """
            MATCH (sc:Scene {project_id: $project_id})
            WITH sc ORDER BY sc.global_seq ASC
            WITH collect(sc) AS scenes
            UNWIND range(0, size(scenes) - 2) AS i
            WITH scenes[i] AS a, scenes[i + 1] AS b
            MERGE (a)-[:NEXT]->(b)
            """
        )

    def get_scene(self, scene_id: str) -> Scene | None:
        rows = self._run(
            "MATCH (sc:Scene {project_id: $project_id, id: $id}) RETURN sc",
            {"id": scene_id},
        )
        return self._node_to_scene(rows[0]["sc"]) if rows else None

    def list_scenes(self, chapter_number: int | None = None) -> list[Scene]:
        if chapter_number is not None:
            rows = self._run(
                """
                MATCH (sc:Scene {project_id: $project_id, chapter_number: $ch})
                RETURN sc ORDER BY sc.scene_number ASC
                """,
                {"ch": chapter_number},
            )
        else:
            rows = self._run(
                "MATCH (sc:Scene {project_id: $project_id}) RETURN sc ORDER BY sc.global_seq ASC"
            )
        return [self._node_to_scene(r["sc"]) for r in rows]

    def _node_to_scene(self, n: dict[str, Any]) -> Scene:
        return Scene(
            id=n["id"],
            project_id=self.project_id,
            chapter_number=int(n["chapter_number"]),
            scene_number=int(n["scene_number"]),
            global_seq=int(n["global_seq"]),
            title=n["title"],
            pov_character_id=n.get("pov_character_id"),
            status=n.get("status", "draft"),
            rough_draft=n.get("rough_draft", ""),
            summary=n.get("summary", ""),
            mood_tags=list(n.get("mood_tags") or []),
            word_count=int(n.get("word_count") or 0),
            content_hash=n.get("content_hash", ""),
            needs_continuity_check=bool(n.get("needs_continuity_check", False)),
        )

    # ------------------------------------------------------------------ Story Bible Entities
    def upsert_entity(
        self,
        entity: EntityRecord,
        *,
        embedding: list[float] | None = None,
    ) -> EntityRecord:
        if entity.kind not in VALID_ENTITY_KINDS:
            raise ValueError(f"Unsupported entity kind: {entity.kind}")
        label = entity.kind
        self._run(
            f"""
            MERGE (e:{label} {{project_id: $project_id, id: $id}})
            SET e.name = $name,
                e.aliases = $aliases,
                e.summary = $summary,
                e.attributes_json = $attributes_json,
                e.kb_path = COALESCE($kb_path, e.kb_path),
                e.source_scene_ids = reduce(
                    acc = COALESCE(e.source_scene_ids, []),
                    sid IN $source_scene_ids |
                    CASE WHEN sid IN acc THEN acc ELSE acc + sid END
                )
            """,
            {
                "id": entity.id,
                "name": entity.name,
                "aliases": entity.aliases,
                "summary": entity.summary,
                "attributes_json": json.dumps(entity.attributes),
                "kb_path": entity.kb_path,
                "source_scene_ids": entity.source_scene_ids,
            },
        )
        if embedding is not None:
            self.ensure_vector_indexes(len(embedding))
            self._run(
                f"MATCH (e:{label} {{project_id: $project_id, id: $id}}) SET e.embedding = $vec",
                {"id": entity.id, "vec": embedding},
            )
        return entity

    def list_entities(self, kind: EntityKind | None = None) -> list[EntityRecord]:
        if kind is not None:
            if kind not in VALID_ENTITY_KINDS:
                raise ValueError(f"Unsupported entity kind: {kind}")
            rows = self._run(
                f"MATCH (e:{kind} {{project_id: $project_id}}) RETURN labels(e) AS lbls, e ORDER BY e.name ASC"
            )
        else:
            rows = self._run(
                """
                MATCH (e {project_id: $project_id})
                WHERE any(l IN labels(e) WHERE l IN ['Character','Location','Faction','Item','WorldRule','Event'])
                RETURN labels(e) AS lbls, e ORDER BY e.name ASC
                """
            )
        return [self._node_to_entity(r["e"], r["lbls"]) for r in rows]

    def get_entity_by_name(self, name: str, kind: EntityKind | None = None) -> EntityRecord | None:
        entities = self.list_entities(kind=kind)
        target = name.lower().strip()
        for ent in entities:
            if ent.name.lower().strip() == target or any(a.lower().strip() == target for a in ent.aliases):
                return ent
        return None

    def delete_entity(self, entity_id: str) -> bool:
        rows = self._run(
            """
            MATCH (e {project_id: $project_id, id: $id})
            WHERE any(l IN labels(e) WHERE l IN ['Character','Location','Faction','Item','WorldRule','Event'])
            DETACH DELETE e
            RETURN count(*) AS deleted
            """,
            {"id": entity_id},
        )
        return bool(rows and rows[0]["deleted"] > 0)

    def _node_to_entity(self, n: dict[str, Any], labels: list[str]) -> EntityRecord:
        kind = next((lbl for lbl in labels if lbl in VALID_ENTITY_KINDS), "Character")
        attrs = json.loads(n.get("attributes_json") or "{}")
        return EntityRecord(
            id=n["id"],
            project_id=self.project_id,
            kind=kind,  # type: ignore[arg-type]
            name=n["name"],
            aliases=list(n.get("aliases") or []),
            summary=n.get("summary", ""),
            attributes=attrs,
            source_scene_ids=list(n.get("source_scene_ids") or []),
            kb_path=n.get("kb_path"),
        )

    def upsert_relationship(
        self,
        *,
        from_entity_id: str,
        to_entity_id: str,
        rel_type: str,
        summary: str,
        from_scene_seq: int,
        source_scene_id: str,
        to_scene_seq: int | None = None,
    ) -> None:
        self._run(
            """
            MATCH (a {project_id: $project_id, id: $from_id})
            MATCH (b {project_id: $project_id, id: $to_id})
            MERGE (a)-[r:RELATES_TO {type: $rel_type, source_scene_id: $source_scene_id}]->(b)
            SET r.summary = $summary,
                r.from_scene_seq = $from_scene_seq,
                r.to_scene_seq = $to_scene_seq
            """,
            {
                "from_id": from_entity_id,
                "to_id": to_entity_id,
                "rel_type": rel_type,
                "summary": summary,
                "from_scene_seq": from_scene_seq,
                "to_scene_seq": to_scene_seq,
                "source_scene_id": source_scene_id,
            },
        )

    # ------------------------------------------------------------------ Temporal Continuity & Provenance
    def upsert_state_assertion(self, assertion: StateAssertion) -> StateAssertion:
        self._run(
            """
            MATCH (sub {project_id: $project_id, id: $subject_id})
            MERGE (sa:StateAssertion {project_id: $project_id, id: $id})
            SET sa.subject_id = $subject_id,
                sa.subject_name = COALESCE($subject_name, sub.name),
                sa.predicate = $predicate,
                sa.object_ref = $object_ref,
                sa.value = $value,
                sa.from_scene_seq = $from_scene_seq,
                sa.to_scene_seq = $to_scene_seq,
                sa.source_scene_id = $source_scene_id,
                sa.superseded_by_scene_id = $superseded_by_scene_id,
                sa.status = $status
            MERGE (sub)-[:HAS_STATE]->(sa)
            WITH sa
            OPTIONAL MATCH (sc:Scene {project_id: $project_id, id: $source_scene_id})
            FOREACH (_ IN CASE WHEN sc IS NOT NULL THEN [1] ELSE [] END |
                MERGE (sc)-[:ESTABLISHES]->(sa)
            )
            """,
            {
                "id": assertion.id,
                "subject_id": assertion.subject_id,
                "subject_name": assertion.subject_name or None,
                "predicate": assertion.predicate,
                "object_ref": assertion.object_ref,
                "value": assertion.value,
                "from_scene_seq": assertion.from_scene_seq,
                "to_scene_seq": assertion.to_scene_seq,
                "source_scene_id": assertion.source_scene_id,
                "superseded_by_scene_id": assertion.superseded_by_scene_id,
                "status": assertion.status,
            },
        )
        return assertion

    def end_prior_assertions(
        self,
        *,
        subject_id: str,
        predicate: str,
        at_scene_seq: int,
        superseded_by_scene_id: str,
    ) -> None:
        """Close currently open assertions for (subject_id, predicate) at at_scene_seq."""
        self._run(
            """
            MATCH (sa:StateAssertion {project_id: $project_id, subject_id: $subject_id, predicate: $predicate})
            WHERE sa.status = 'active' AND sa.from_scene_seq < $at_seq AND sa.to_scene_seq IS NULL
            SET sa.to_scene_seq = $at_seq,
                sa.superseded_by_scene_id = $superseded_by_scene_id,
                sa.status = 'ended'
            """,
            {
                "subject_id": subject_id,
                "predicate": predicate,
                "at_seq": at_scene_seq,
                "superseded_by_scene_id": superseded_by_scene_id,
            },
        )

    def get_state_as_of(
        self,
        scene_seq: int,
        entity_ids: list[str] | None = None,
    ) -> list[StateAssertion]:
        """Return deterministic point-in-time Canon state valid at global_seq == scene_seq."""
        if entity_ids is not None:
            rows = self._run(
                """
                MATCH (sa:StateAssertion {project_id: $project_id})
                WHERE sa.status <> 'retracted'
                  AND sa.subject_id IN $eids
                  AND sa.from_scene_seq <= $target_seq
                  AND (sa.to_scene_seq IS NULL OR sa.to_scene_seq > $target_seq)
                RETURN sa ORDER BY sa.from_scene_seq ASC
                """,
                {"target_seq": scene_seq, "eids": entity_ids},
            )
        else:
            rows = self._run(
                """
                MATCH (sa:StateAssertion {project_id: $project_id})
                WHERE sa.status <> 'retracted'
                  AND sa.from_scene_seq <= $target_seq
                  AND (sa.to_scene_seq IS NULL OR sa.to_scene_seq > $target_seq)
                RETURN sa ORDER BY sa.from_scene_seq ASC
                """,
                {"target_seq": scene_seq},
            )
        return [self._node_to_assertion(r["sa"]) for r in rows]

    def list_assertions_for_scene(self, scene_id: str) -> list[StateAssertion]:
        rows = self._run(
            """
            MATCH (sa:StateAssertion {project_id: $project_id, source_scene_id: $sid})
            WHERE sa.status <> 'retracted'
            RETURN sa ORDER BY sa.from_scene_seq ASC
            """,
            {"sid": scene_id},
        )
        return [self._node_to_assertion(r["sa"]) for r in rows]

    def reconcile_scene_provenance(
        self,
        *,
        scene_id: str,
        scene_seq: int,
        retracted_assertion_ids: list[str],
        affected_entity_ids: list[str],
        reason: str = "Upstream scene revised",
    ) -> list[ContinuityFlag]:
        """Retract approved obsolete sole-source facts & flag affected downstream Scenes/Chapters."""
        if retracted_assertion_ids:
            self._run(
                """
                MATCH (sa:StateAssertion {project_id: $project_id, source_scene_id: $sid})
                WHERE sa.id IN $ids
                SET sa.status = 'retracted'
                """,
                {"sid": scene_id, "ids": retracted_assertion_ids},
            )
            # Re-open any assertion previously ended solely by this scene if needed
            self._run(
                """
                MATCH (sa:StateAssertion {project_id: $project_id, superseded_by_scene_id: $sid})
                WHERE sa.status = 'ended'
                SET sa.to_scene_seq = NULL,
                    sa.superseded_by_scene_id = NULL,
                    sa.status = 'active'
                """,
                {"sid": scene_id},
            )

        if not affected_entity_ids:
            return []

        rows = self._run(
            """
            MATCH (sc:Scene {project_id: $project_id})
            WHERE sc.global_seq > $scene_seq
              AND (
                sc.pov_character_id IN $eids
                OR EXISTS {
                    MATCH (sc)-[:FEATURES]->(e {project_id: $project_id})
                    WHERE e.id IN $eids
                }
                OR EXISTS {
                    MATCH (sc)-[:ESTABLISHES]->(sa:StateAssertion {project_id: $project_id})
                    WHERE sa.subject_id IN $eids
                }
              )
            SET sc.needs_continuity_check = true
            WITH sc
            OPTIONAL MATCH (ch:Chapter {project_id: $project_id, number: sc.chapter_number})
            SET ch.needs_continuity_check = true
            RETURN sc.id AS scene_id, ch.id AS chapter_id
            """,
            {"scene_seq": scene_seq, "eids": affected_entity_ids},
        )
        flags: list[ContinuityFlag] = []
        seen_chapters: set[str] = set()
        for r in rows:
            flags.append(
                ContinuityFlag(
                    target_type="scene",
                    target_id=r["scene_id"],
                    reason=reason,
                    source_scene_id=scene_id,
                )
            )
            if r.get("chapter_id") and r["chapter_id"] not in seen_chapters:
                seen_chapters.add(r["chapter_id"])
                flags.append(
                    ContinuityFlag(
                        target_type="chapter",
                        target_id=r["chapter_id"],
                        reason=reason,
                        source_scene_id=scene_id,
                    )
                )
        return flags

    def _node_to_assertion(self, n: dict[str, Any]) -> StateAssertion:
        return StateAssertion(
            id=n["id"],
            project_id=self.project_id,
            subject_id=n["subject_id"],
            subject_name=n.get("subject_name", ""),
            predicate=n["predicate"],
            object_ref=n.get("object_ref", ""),
            value=n["value"],
            from_scene_seq=int(n["from_scene_seq"]),
            to_scene_seq=int(n["to_scene_seq"]) if n.get("to_scene_seq") is not None else None,
            source_scene_id=n["source_scene_id"],
            superseded_by_scene_id=n.get("superseded_by_scene_id"),
            status=n.get("status", "active"),
        )

    # ------------------------------------------------------------------ Promises
    def upsert_promise(self, promise: Promise) -> Promise:
        self._run(
            """
            MERGE (p:Promise {project_id: $project_id, code: $code})
            SET p.id = COALESCE(p.id, $id),
                p.description = $description,
                p.status = $status,
                p.planted_in = $planted_in,
                p.advances = $advances,
                p.payoff = $payoff,
                p.planted_scene_seq = $planted_scene_seq,
                p.last_advanced_scene_seq = $last_advanced_scene_seq,
                p.paid_scene_seq = $paid_scene_seq,
                p.source_scene_ids = $source_scene_ids
            """,
            promise.model_dump(exclude={"project_id"}),
        )
        return promise

    def list_promises(self, status: str | None = None) -> list[Promise]:
        if status:
            rows = self._run(
                "MATCH (p:Promise {project_id: $project_id, status: $st}) RETURN p ORDER BY p.code ASC",
                {"st": status},
            )
        else:
            rows = self._run(
                "MATCH (p:Promise {project_id: $project_id}) RETURN p ORDER BY p.code ASC"
            )
        return [
            Promise(
                id=r["p"].get("id", f"pr_{r['p']['code']}"),
                project_id=self.project_id,
                code=r["p"]["code"],
                description=r["p"]["description"],
                status=r["p"].get("status", "planted"),
                planted_in=r["p"].get("planted_in", ""),
                advances=r["p"].get("advances", ""),
                payoff=r["p"].get("payoff", ""),
                planted_scene_seq=r["p"].get("planted_scene_seq"),
                last_advanced_scene_seq=r["p"].get("last_advanced_scene_seq"),
                paid_scene_seq=r["p"].get("paid_scene_seq"),
                source_scene_ids=list(r["p"].get("source_scene_ids") or []),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------ 3-Layer Voice Profile
    def upsert_voice_profile(self, voice: VoiceProfile) -> VoiceProfile:
        self._run(
            """
            MERGE (s:Story {project_id: $project_id, id: $project_id})
            MERGE (v:VoiceProfile {project_id: $project_id})
            SET v.pov = $pov,
                v.tense = $tense,
                v.distance = $distance,
                v.cadence = $cadence,
                v.tone = $tone,
                v.sheet_markdown = $sheet_markdown,
                v.vocab_preferred = $vocab_preferred,
                v.vocab_avoided = $vocab_avoided
            MERGE (s)-[:HAS_VOICE]->(v)
            """,
            {
                "pov": voice.pov,
                "tense": voice.tense,
                "distance": voice.distance,
                "cadence": voice.cadence,
                "tone": voice.tone,
                "sheet_markdown": voice.sheet_markdown,
                "vocab_preferred": voice.vocab_preferred,
                "vocab_avoided": voice.vocab_avoided,
            },
        )
        return voice

    def upsert_voice_rule(self, rule: VoiceRule) -> VoiceRule:
        self._run(
            """
            MERGE (v:VoiceProfile {project_id: $project_id})
            MERGE (r:VoiceRule {project_id: $project_id, id: $id})
            SET r.rule_text = $rule_text,
                r.category = $category,
                r.status = $status,
                r.evidence_count = $evidence_count,
                r.source_scene_ids = $source_scene_ids
            MERGE (v)-[:HAS_RULE]->(r)
            """,
            rule.model_dump(exclude={"project_id"}),
        )
        return rule

    def upsert_style_sample(
        self,
        sample: StyleSample,
        *,
        embedding: list[float] | None = None,
    ) -> StyleSample:
        self._run(
            """
            MERGE (v:VoiceProfile {project_id: $project_id})
            MERGE (ss:StyleSample {project_id: $project_id, id: $id})
            SET ss.title = $title,
                ss.mood_tags = $mood_tags,
                ss.excerpt = $excerpt,
                ss.notes = $notes,
                ss.source_scene_id = $source_scene_id
            MERGE (v)-[:HAS_SAMPLE]->(ss)
            """,
            sample.model_dump(exclude={"project_id"}),
        )
        if embedding is not None:
            self.ensure_vector_indexes(len(embedding))
            self._run(
                "MATCH (ss:StyleSample {project_id: $project_id, id: $id}) SET ss.embedding = $vec",
                {"id": sample.id, "vec": embedding},
            )
        return sample

    def get_voice_profile(self) -> VoiceProfile:
        rows = self._run("MATCH (v:VoiceProfile {project_id: $project_id}) RETURN v")
        rule_rows = self._run(
            "MATCH (r:VoiceRule {project_id: $project_id}) RETURN r ORDER BY r.evidence_count DESC"
        )
        sample_rows = self._run(
            "MATCH (ss:StyleSample {project_id: $project_id}) RETURN ss ORDER BY ss.title ASC"
        )
        rules = [
            VoiceRule(
                id=r["r"]["id"],
                project_id=self.project_id,
                rule_text=r["r"]["rule_text"],
                category=r["r"].get("category", "general"),
                status=r["r"].get("status", "proposed"),
                evidence_count=int(r["r"].get("evidence_count") or 1),
                source_scene_ids=list(r["r"].get("source_scene_ids") or []),
            )
            for r in rule_rows
        ]
        samples = [
            StyleSample(
                id=r["ss"]["id"],
                project_id=self.project_id,
                title=r["ss"]["title"],
                mood_tags=list(r["ss"].get("mood_tags") or []),
                excerpt=r["ss"]["excerpt"],
                notes=r["ss"].get("notes", ""),
                source_scene_id=r["ss"].get("source_scene_id"),
            )
            for r in sample_rows
        ]
        if not rows:
            return VoiceProfile(project_id=self.project_id, rules=rules, samples=samples)
        v = rows[0]["v"]
        return VoiceProfile(
            project_id=self.project_id,
            pov=v.get("pov", "close third person"),
            tense=v.get("tense", "past"),
            distance=v.get("distance", "deep"),
            cadence=v.get("cadence", ""),
            tone=v.get("tone", ""),
            sheet_markdown=v.get("sheet_markdown", ""),
            vocab_preferred=list(v.get("vocab_preferred") or []),
            vocab_avoided=list(v.get("vocab_avoided") or []),
            rules=rules,
            samples=samples,
        )

    # ------------------------------------------------------------------ Rejected Facts & Overrides
    def add_rejected_fact(self, rejected: RejectedFact) -> RejectedFact:
        self._run(
            """
            MERGE (rf:RejectedFact {project_id: $project_id, fingerprint: $fingerprint})
            SET rf.id = COALESCE(rf.id, $id),
                rf.fact_summary = $fact_summary,
                rf.reason = $reason,
                rf.rejected_at = $rejected_at
            """,
            rejected.model_dump(exclude={"project_id"}),
        )
        return rejected

    def list_rejected_facts(self) -> list[RejectedFact]:
        rows = self._run("MATCH (rf:RejectedFact {project_id: $project_id}) RETURN rf")
        return [
            RejectedFact(
                id=r["rf"]["id"],
                project_id=self.project_id,
                fingerprint=r["rf"]["fingerprint"],
                fact_summary=r["rf"]["fact_summary"],
                reason=r["rf"].get("reason", ""),
                rejected_at=r["rf"].get("rejected_at", ""),
            )
            for r in rows
        ]

    def list_rejected_fingerprints(self) -> set[str]:
        return {rf.fingerprint for rf in self.list_rejected_facts()}

    def upsert_deliberate_override(self, override: DeliberateOverride) -> DeliberateOverride:
        self._run(
            """
            MERGE (ov:DeliberateOverride {project_id: $project_id, id: $id})
            SET ov.check_id = $check_id,
                ov.scope = $scope,
                ov.target_id = $target_id,
                ov.reason = $reason
            """,
            override.model_dump(exclude={"project_id"}),
        )
        return override

    def list_deliberate_overrides(self) -> list[DeliberateOverride]:
        rows = self._run("MATCH (ov:DeliberateOverride {project_id: $project_id}) RETURN ov")
        return [
            DeliberateOverride(
                id=r["ov"]["id"],
                project_id=self.project_id,
                check_id=r["ov"]["check_id"],
                scope=r["ov"].get("scope", "project"),
                target_id=r["ov"].get("target_id"),
                reason=r["ov"].get("reason", ""),
            )
            for r in rows
        ]

    def delete_deliberate_override(self, override_id: str) -> bool:
        rows = self._run(
            "MATCH (ov:DeliberateOverride {project_id: $project_id, id: $id}) DELETE ov RETURN count(*) AS c",
            {"id": override_id},
        )
        return bool(rows and rows[0]["c"] > 0)

    # ------------------------------------------------------------------ Hybrid Vector + Full-Text Search
    def search_hybrid(
        self,
        query_text: str,
        *,
        query_embedding: list[float] | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Combine Neo4j HNSW vector search (when embedding provided) with Lucene full-text search."""
        merged: dict[str, dict[str, Any]] = {}

        # 1. Full-text search (always works, zero API keys)
        cleaned = " ".join(w for w in query_text.replace('"', " ").split() if len(w) > 1)
        if cleaned:
            for idx_name in ("kb_entity_fulltext", "kb_scene_fulltext"):
                try:
                    rows = self._run(
                        f"""
                        CALL db.index.fulltext.queryNodes('{idx_name}', $q) YIELD node, score
                        WHERE node.project_id = $project_id
                        RETURN node.id AS id, labels(node) AS labels,
                               COALESCE(node.name, node.title, '') AS title,
                               COALESCE(node.summary, '') AS summary,
                               score
                        LIMIT $limit
                        """,
                        {"q": cleaned, "limit": limit},
                    )
                    for r in rows:
                        key = r["id"]
                        prev = merged.get(key)
                        score = float(r["score"])
                        if prev is None or score > prev["score"]:
                            merged[key] = {
                                "id": key,
                                "labels": r["labels"],
                                "title": r["title"],
                                "summary": r["summary"],
                                "score": score,
                                "source": "fulltext",
                            }
                except Exception as exc:
                    logger.debug("Fulltext query on %s skipped: %s", idx_name, exc)

        # 2. Vector search (optional when embedding is supplied)
        if query_embedding is not None:
            self.ensure_vector_indexes(len(query_embedding))
            for idx_name, _, _ in VECTOR_INDEX_SPECS:
                try:
                    rows = self._run(
                        f"""
                        CALL db.index.vector.queryNodes('{idx_name}', $k, $vec) YIELD node, score
                        WHERE node.project_id = $project_id
                        RETURN node.id AS id, labels(node) AS labels,
                               COALESCE(node.name, node.title, '') AS title,
                               COALESCE(node.summary, node.excerpt, '') AS summary,
                               score
                        """,
                        {"k": limit * 2, "vec": query_embedding},
                    )
                    for r in rows:
                        key = r["id"]
                        score = float(r["score"]) + 1.0  # slight boost for semantic match
                        prev = merged.get(key)
                        if prev is None:
                            merged[key] = {
                                "id": key,
                                "labels": r["labels"],
                                "title": r["title"],
                                "summary": r["summary"],
                                "score": score,
                                "source": "vector",
                            }
                        else:
                            prev["score"] += score
                            prev["source"] = "hybrid"
                except Exception as exc:
                    logger.debug("Vector query on %s skipped: %s", idx_name, exc)

        return sorted(merged.values(), key=lambda x: x["score"], reverse=True)[:limit]

    def get_graph_snapshot(self, as_of_scene_seq: int | None = None) -> dict[str, Any]:
        """Return nodes & edges JSON for the Web UI Story Bible Graph Explorer."""
        entities = self.list_entities()
        nodes = [
            {
                "id": e.id,
                "label": e.name,
                "kind": e.kind,
                "summary": e.summary,
                "aliases": e.aliases,
                "source_scene_ids": e.source_scene_ids,
            }
            for e in entities
        ]
        if as_of_scene_seq is not None:
            rel_rows = self._run(
                """
                MATCH (a {project_id: $project_id})-[r:RELATES_TO]->(b {project_id: $project_id})
                WHERE r.from_scene_seq <= $seq AND (r.to_scene_seq IS NULL OR r.to_scene_seq > $seq)
                RETURN a.id AS source, b.id AS target, r.type AS type, r.summary AS summary
                """,
                {"seq": as_of_scene_seq},
            )
            assertions = self.get_state_as_of(as_of_scene_seq)
        else:
            rel_rows = self._run(
                """
                MATCH (a {project_id: $project_id})-[r:RELATES_TO]->(b {project_id: $project_id})
                RETURN a.id AS source, b.id AS target, r.type AS type, r.summary AS summary
                """
            )
            assertions = [
                self._node_to_assertion(r["sa"])
                for r in self._run(
                    "MATCH (sa:StateAssertion {project_id: $project_id}) WHERE sa.status <> 'retracted' RETURN sa"
                )
            ]
        return {
            "nodes": nodes,
            "edges": [dict(r) for r in rel_rows],
            "assertions": [a.model_dump() for a in assertions],
        }
