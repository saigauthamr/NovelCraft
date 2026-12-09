"""In-memory implementation of the KnowledgeBaseRepository interface for fast unit tests."""

from __future__ import annotations

import math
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


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class InMemoryKnowledgeBase:
    """Drop-in in-memory KB matching KnowledgeBaseRepository for unit & mocked-graph tests."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        self.story: dict[str, Any] = {}
        self.chapters: dict[int, Chapter] = {}
        self.scenes: dict[str, Scene] = {}
        self.scene_features: dict[str, set[str]] = {}
        self.entities: dict[str, EntityRecord] = {}
        self.embeddings: dict[str, list[float]] = {}
        self.relationships: list[dict[str, Any]] = []
        self.assertions: dict[str, StateAssertion] = {}
        self.promises: dict[str, Promise] = {}
        self.voice: VoiceProfile = VoiceProfile(project_id=project_id)
        self.voice_rules: dict[str, VoiceRule] = {}
        self.style_samples: dict[str, StyleSample] = {}
        self.rejected_facts: dict[str, RejectedFact] = {}
        self.overrides: dict[str, DeliberateOverride] = {}

    def bootstrap_schema(self, embedding_dimensions: int | None = None) -> None:
        return None

    def ensure_vector_indexes(self, dimensions: int) -> None:
        return None

    def purge_project_data(self) -> None:
        self.chapters.clear()
        self.scenes.clear()
        self.entities.clear()
        self.assertions.clear()
        self.promises.clear()

    def upsert_story(self, title: str, slug: str, genre: str = "", settings_json: str = "{}") -> None:
        self.story = {"title": title, "slug": slug, "genre": genre, "settings_json": settings_json}

    def upsert_chapter(self, chapter: Chapter) -> Chapter:
        self.chapters[chapter.number] = chapter
        return chapter

    def list_chapters(self) -> list[Chapter]:
        return [self.chapters[k] for k in sorted(self.chapters)]

    def upsert_scene(
        self,
        scene: Scene,
        *,
        summary_embedding: list[float] | None = None,
        featured_entity_ids: list[str] | None = None,
    ) -> Scene:
        self.scenes[scene.id] = scene
        if scene.chapter_number not in self.chapters:
            self.chapters[scene.chapter_number] = Chapter(
                project_id=self.project_id,
                number=scene.chapter_number,
                title=f"Chapter {scene.chapter_number}",
            )
        if summary_embedding is not None:
            self.embeddings[scene.id] = summary_embedding
        if featured_entity_ids:
            self.scene_features.setdefault(scene.id, set()).update(featured_entity_ids)
        return scene

    def get_scene(self, scene_id: str) -> Scene | None:
        return self.scenes.get(scene_id)

    def list_scenes(self, chapter_number: int | None = None) -> list[Scene]:
        items = list(self.scenes.values())
        if chapter_number is not None:
            items = [s for s in items if s.chapter_number == chapter_number]
            return sorted(items, key=lambda s: s.scene_number)
        return sorted(items, key=lambda s: s.global_seq)

    def upsert_entity(self, entity: EntityRecord, *, embedding: list[float] | None = None) -> EntityRecord:
        existing = self.entities.get(entity.id)
        if existing:
            merged_sources = list(dict.fromkeys([*existing.source_scene_ids, *entity.source_scene_ids]))
            entity = entity.model_copy(update={"source_scene_ids": merged_sources})
        self.entities[entity.id] = entity
        if embedding is not None:
            self.embeddings[entity.id] = embedding
        return entity

    def list_entities(self, kind: EntityKind | None = None) -> list[EntityRecord]:
        vals = list(self.entities.values())
        if kind is not None:
            vals = [e for e in vals if e.kind == kind]
        return sorted(vals, key=lambda e: e.name)

    def get_entity_by_name(self, name: str, kind: EntityKind | None = None) -> EntityRecord | None:
        target = name.lower().strip()
        for ent in self.list_entities(kind=kind):
            if ent.name.lower().strip() == target or any(a.lower().strip() == target for a in ent.aliases):
                return ent
        return None

    def delete_entity(self, entity_id: str) -> bool:
        return self.entities.pop(entity_id, None) is not None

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
        self.relationships.append(
            {
                "source": from_entity_id,
                "target": to_entity_id,
                "type": rel_type,
                "summary": summary,
                "from_scene_seq": from_scene_seq,
                "to_scene_seq": to_scene_seq,
                "source_scene_id": source_scene_id,
            }
        )

    def upsert_state_assertion(self, assertion: StateAssertion) -> StateAssertion:
        self.assertions[assertion.id] = assertion
        return assertion

    def end_prior_assertions(
        self,
        *,
        subject_id: str,
        predicate: str,
        at_scene_seq: int,
        superseded_by_scene_id: str,
    ) -> None:
        for aid, sa in list(self.assertions.items()):
            if (
                sa.subject_id == subject_id
                and sa.predicate == predicate
                and sa.status == "active"
                and sa.from_scene_seq < at_scene_seq
                and sa.to_scene_seq is None
            ):
                self.assertions[aid] = sa.model_copy(
                    update={
                        "to_scene_seq": at_scene_seq,
                        "superseded_by_scene_id": superseded_by_scene_id,
                        "status": "ended",
                    }
                )

    def get_state_as_of(self, scene_seq: int, entity_ids: list[str] | None = None) -> list[StateAssertion]:
        out: list[StateAssertion] = []
        for sa in self.assertions.values():
            if sa.status == "retracted":
                continue
            if entity_ids is not None and sa.subject_id not in entity_ids:
                continue
            if sa.from_scene_seq <= scene_seq and (sa.to_scene_seq is None or sa.to_scene_seq > scene_seq):
                out.append(sa)
        return sorted(out, key=lambda a: a.from_scene_seq)

    def list_assertions_for_scene(self, scene_id: str) -> list[StateAssertion]:
        return [
            sa
            for sa in self.assertions.values()
            if sa.source_scene_id == scene_id and sa.status != "retracted"
        ]

    def reconcile_scene_provenance(
        self,
        *,
        scene_id: str,
        scene_seq: int,
        retracted_assertion_ids: list[str],
        affected_entity_ids: list[str],
        reason: str = "Upstream scene revised",
    ) -> list[ContinuityFlag]:
        for aid in retracted_assertion_ids:
            sa = self.assertions.get(aid)
            if sa and sa.source_scene_id == scene_id:
                self.assertions[aid] = sa.model_copy(update={"status": "retracted"})
        if retracted_assertion_ids:
            for aid, sa in list(self.assertions.items()):
                if sa.superseded_by_scene_id == scene_id and sa.status == "ended":
                    self.assertions[aid] = sa.model_copy(
                        update={"to_scene_seq": None, "superseded_by_scene_id": None, "status": "active"}
                    )

        flags: list[ContinuityFlag] = []
        seen_ch: set[int] = set()
        aff = set(affected_entity_ids)
        for sid, sc in list(self.scenes.items()):
            if sc.global_seq <= scene_seq:
                continue
            touched = (
                (sc.pov_character_id in aff)
                or bool(self.scene_features.get(sid, set()) & aff)
                or any(sa.source_scene_id == sid and sa.subject_id in aff for sa in self.assertions.values())
            )
            if touched:
                self.scenes[sid] = sc.model_copy(update={"needs_continuity_check": True})
                flags.append(
                    ContinuityFlag(
                        target_type="scene",
                        target_id=sid,
                        reason=reason,
                        source_scene_id=scene_id,
                    )
                )
                ch = self.chapters.get(sc.chapter_number)
                if ch and sc.chapter_number not in seen_ch:
                    seen_ch.add(sc.chapter_number)
                    self.chapters[sc.chapter_number] = ch.model_copy(update={"needs_continuity_check": True})
                    flags.append(
                        ContinuityFlag(
                            target_type="chapter",
                            target_id=ch.id,
                            reason=reason,
                            source_scene_id=scene_id,
                        )
                    )
        return flags

    def upsert_promise(self, promise: Promise) -> Promise:
        self.promises[promise.code] = promise
        return promise

    def list_promises(self, status: str | None = None) -> list[Promise]:
        vals = list(self.promises.values())
        if status:
            vals = [p for p in vals if p.status == status]
        return sorted(vals, key=lambda p: p.code)

    def upsert_voice_profile(self, voice: VoiceProfile) -> VoiceProfile:
        self.voice = voice
        return voice

    def upsert_voice_rule(self, rule: VoiceRule) -> VoiceRule:
        self.voice_rules[rule.id] = rule
        return rule

    def upsert_style_sample(
        self, sample: StyleSample, *, embedding: list[float] | None = None
    ) -> StyleSample:
        self.style_samples[sample.id] = sample
        if embedding is not None:
            self.embeddings[sample.id] = embedding
        return sample

    def get_voice_profile(self) -> VoiceProfile:
        return self.voice.model_copy(
            update={
                "rules": sorted(self.voice_rules.values(), key=lambda r: -r.evidence_count),
                "samples": sorted(self.style_samples.values(), key=lambda s: s.title),
            }
        )

    def add_rejected_fact(self, rejected: RejectedFact) -> RejectedFact:
        self.rejected_facts[rejected.fingerprint] = rejected
        return rejected

    def list_rejected_facts(self) -> list[RejectedFact]:
        return list(self.rejected_facts.values())

    def list_rejected_fingerprints(self) -> set[str]:
        return set(self.rejected_facts.keys())

    def upsert_deliberate_override(self, override: DeliberateOverride) -> DeliberateOverride:
        self.overrides[override.id] = override
        return override

    def list_deliberate_overrides(self) -> list[DeliberateOverride]:
        return list(self.overrides.values())

    def delete_deliberate_override(self, override_id: str) -> bool:
        return self.overrides.pop(override_id, None) is not None

    def search_hybrid(
        self,
        query_text: str,
        *,
        query_embedding: list[float] | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        tokens = {w.lower() for w in query_text.split() if len(w) > 1}
        scored: list[dict[str, Any]] = []
        candidates: list[tuple[str, list[str], str, str]] = [
            (e.id, [e.kind], e.name, e.summary) for e in self.entities.values()
        ] + [(s.id, ["Scene"], s.title, s.summary) for s in self.scenes.values()]
        for cid, labels, title, summary in candidates:
            hay = f"{title} {summary}".lower()
            ft_score = sum(1.0 for t in tokens if t in hay)
            vec_score = 0.0
            if query_embedding and cid in self.embeddings:
                vec_score = _cosine(query_embedding, self.embeddings[cid])
            total = ft_score + (vec_score * 2.0 if vec_score > 0 else 0.0)
            if total > 0:
                scored.append(
                    {
                        "id": cid,
                        "labels": labels,
                        "title": title,
                        "summary": summary,
                        "score": total,
                        "source": "hybrid" if (ft_score and vec_score) else ("vector" if vec_score else "fulltext"),
                    }
                )
        return sorted(scored, key=lambda x: x["score"], reverse=True)[:limit]

    def get_graph_snapshot(self, as_of_scene_seq: int | None = None) -> dict[str, Any]:
        nodes = [
            {
                "id": e.id,
                "label": e.name,
                "kind": e.kind,
                "summary": e.summary,
                "aliases": e.aliases,
                "source_scene_ids": e.source_scene_ids,
            }
            for e in self.entities.values()
        ]
        if as_of_scene_seq is not None:
            edges = [
                r
                for r in self.relationships
                if r["from_scene_seq"] <= as_of_scene_seq
                and (r["to_scene_seq"] is None or r["to_scene_seq"] > as_of_scene_seq)
            ]
            assertions = self.get_state_as_of(as_of_scene_seq)
        else:
            edges = list(self.relationships)
            assertions = [a for a in self.assertions.values() if a.status != "retracted"]
        return {"nodes": nodes, "edges": edges, "assertions": [a.model_dump() for a in assertions]}
