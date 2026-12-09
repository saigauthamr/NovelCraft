"""Core NovelCraft domain models."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

OwnershipRole = Literal["writer", "ai"]
CraftLanguageLevel = Literal["none", "plain", "full"]
CheckInCadence = Literal["scene", "chapter", "arc"]
SceneStatus = Literal["draft", "awaiting_review", "needs_revision", "accepted"]
FactTier = Literal["major", "minor"]
FactAction = Literal["add", "update", "retract"]
PromiseStatus = Literal["planned", "planted", "advancing", "paid", "dropped"]
EntityKind = Literal["Character", "Location", "Faction", "Item", "WorldRule", "Event"]
FindingSeverity = Literal["critical", "major", "minor", "note"]
ModelSlotName = Literal["planner", "drafter", "critic", "reviser", "extractor", "embedding"]
ProviderKind = Literal[
    "anthropic",
    "gemini",
    "openai",
    "openrouter",
    "ollama",
    "lmstudio",
    "openai_compat",
]


def new_id(prefix: str = "") -> str:
    uid = uuid4().hex[:12]
    return f"{prefix}_{uid}" if prefix else uid


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "untitled"


def make_neo4j_db_name(slug: str) -> str:
    """Create a valid Neo4j/DozerDB database name (lowercase alnum, <= 63 chars)."""
    cleaned = re.sub(r"[^a-z0-9]+", "", slug.lower()) or "story"
    return f"nc{cleaned}"[:63]


def sha256_text(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class OwnershipPreset(BaseModel):
    """Per-Project ownership settings matching fiction-craft-skills."""

    preset: str = "custom"
    plan: OwnershipRole = "writer"
    draft: OwnershipRole = "ai"
    revise: OwnershipRole = "ai"
    craft_language: CraftLanguageLevel = "plain"
    check_in: CheckInCadence = "scene"


class Chapter(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ch"))
    project_id: str
    number: int
    title: str
    slug: str = ""
    status: str = "draft"
    card_summary: str = ""
    content_hash: str = ""
    needs_continuity_check: bool = False

    def model_post_init(self, __context: object) -> None:
        if not self.slug:
            self.slug = slugify(self.title)


class SceneBrief(BaseModel):
    """Pre-drafting living plan for a Scene."""

    pov_character: str = ""
    want: str = ""
    dread: str = ""
    blind_spot: str = ""
    sensory_focus: str = ""
    word_budget: int = 1200
    promises_touched: list[str] = Field(default_factory=list)
    mood_tags: list[str] = Field(default_factory=list)


class Scene(BaseModel):
    id: str = Field(default_factory=lambda: new_id("sc"))
    project_id: str
    chapter_number: int
    scene_number: int
    global_seq: int
    title: str
    pov_character_id: str | None = None
    status: SceneStatus = "draft"
    rough_draft: str = ""
    prose: str = ""
    summary: str = ""
    mood_tags: list[str] = Field(default_factory=list)
    word_count: int = 0
    content_hash: str = ""
    needs_continuity_check: bool = False


class ChapterCard(BaseModel):
    chapter_number: int
    title: str
    source_hash: str
    summary: str
    characters_present: list[str] = Field(default_factory=list)
    promises_moved: list[str] = Field(default_factory=list)
    open_hooks: list[str] = Field(default_factory=list)


class EntityRecord(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ent"))
    project_id: str
    kind: EntityKind
    name: str
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""
    attributes: dict[str, object] = Field(default_factory=dict)
    source_scene_ids: list[str] = Field(default_factory=list)
    kb_path: str | None = None


class StateAssertion(BaseModel):
    """Point-in-time Canon assertion scoped to [from_scene_seq, to_scene_seq)."""

    id: str = Field(default_factory=lambda: new_id("st"))
    project_id: str
    subject_id: str
    subject_name: str = ""
    predicate: str
    object_ref: str = ""
    value: str
    from_scene_seq: int
    to_scene_seq: int | None = None
    source_scene_id: str
    superseded_by_scene_id: str | None = None
    status: Literal["active", "ended", "retracted"] = "active"


class CandidateFact(BaseModel):
    """Extracted assertion awaiting human approval into Canon."""

    id: str = Field(default_factory=lambda: new_id("cf"))
    tier: FactTier
    action: FactAction = "add"
    entity_kind: EntityKind | Literal["StateAssertion", "Promise", "Relationship"] = "StateAssertion"
    subject_name: str
    predicate: str = ""
    value: str
    summary: str
    contradicts_existing: str | None = None
    target_id: str | None = None
    source_scene_id: str | None = None

    def fingerprint(self) -> str:
        raw = f"{self.entity_kind}|{self.subject_name.lower().strip()}|{self.predicate.lower().strip()}|{self.value.lower().strip()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class RejectedFact(BaseModel):
    id: str = Field(default_factory=lambda: new_id("rf"))
    project_id: str
    fingerprint: str
    fact_summary: str
    reason: str = ""
    rejected_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class Promise(BaseModel):
    id: str = Field(default_factory=lambda: new_id("pr"))
    project_id: str
    code: str
    description: str
    status: PromiseStatus = "planted"
    planted_in: str = ""
    advances: str = ""
    payoff: str = ""
    planted_scene_seq: int | None = None
    last_advanced_scene_seq: int | None = None
    paid_scene_seq: int | None = None
    source_scene_ids: list[str] = Field(default_factory=list)


class ContinuityFlag(BaseModel):
    target_type: Literal["scene", "chapter"]
    target_id: str
    reason: str
    source_scene_id: str


class VoiceRule(BaseModel):
    id: str = Field(default_factory=lambda: new_id("vr"))
    project_id: str
    rule_text: str
    category: str = "general"
    status: Literal["proposed", "confirmed", "rejected"] = "proposed"
    evidence_count: int = 1
    source_scene_ids: list[str] = Field(default_factory=list)


class StyleSample(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ss"))
    project_id: str
    title: str
    mood_tags: list[str] = Field(default_factory=list)
    excerpt: str
    notes: str = ""
    source_scene_id: str | None = None


class VoiceProfile(BaseModel):
    project_id: str
    pov: str = "close third person"
    tense: str = "past"
    distance: str = "deep"
    cadence: str = ""
    tone: str = ""
    sheet_markdown: str = ""
    vocab_preferred: list[str] = Field(default_factory=list)
    vocab_avoided: list[str] = Field(default_factory=list)
    rules: list[VoiceRule] = Field(default_factory=list)
    samples: list[StyleSample] = Field(default_factory=list)


class CraftCheck(BaseModel):
    id: str
    framework: str
    stage_tags: list[str] = Field(default_factory=list)
    title: str
    prompt: str
    plain_explanation: str = ""


class DeliberateOverride(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ov"))
    project_id: str
    check_id: str
    scope: Literal["project", "chapter", "scene"] = "project"
    target_id: str | None = None
    reason: str


class Finding(BaseModel):
    id: str = Field(default_factory=lambda: new_id("fnd"))
    check_id: str | None = None
    category: Literal["continuity", "craft", "prose", "habits", "vocab"] = "craft"
    severity: FindingSeverity = "major"
    line_number: int | None = None
    excerpt: str = ""
    message: str
    suggestion: str = ""
    status: Literal["open", "fixed", "declined"] = "open"
    decline_reason: str | None = None


class ModelTarget(BaseModel):
    provider_id: str
    model_id: str
    context_window: int = 128_000
    max_output_tokens: int = 4096
    temperature: float | None = None
    extra_params: dict[str, object] = Field(default_factory=dict)
