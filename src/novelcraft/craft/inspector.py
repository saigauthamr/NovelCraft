"""Zero-LLM deterministic project inspector powering `story-next` recommendations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from novelcraft.storage.markdown import MarkdownProjectStore


@dataclass
class NextActionRecommendation:
    action_id: str
    title: str
    reason: str
    workflow: str
    target_id: str | None = None
    priority: int = 50
    details: dict[str, Any] = field(default_factory=dict)


def inspect_project(
    *,
    md_store: MarkdownProjectStore,
    kb: Any,
    recorded_hashes: dict[str, str] | None = None,
    delivered_scene_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Inspect Markdown + Neo4j state with zero LLM calls and return prioritized next actions."""
    recommendations: list[NextActionRecommendation] = []

    # 1. External Markdown drift
    drifts = md_store.detect_sync_drift(recorded_hashes or {}) if recorded_hashes else []
    if drifts:
        recommendations.append(
            NextActionRecommendation(
                action_id="sync_external_edits",
                title=f"Sync {len(drifts)} externally edited file(s) into Neo4j",
                reason="Files in kb/ or work/ changed on disk since the last sync.",
                workflow="adopt_sync",
                priority=10,
                details={"files": [d.rel_path for d in drifts[:10]]},
            )
        )

    # 2. Missing voice sheet or story spec
    voice = kb.get_voice_profile()
    if not voice.sheet_markdown and (not md_store.exists("kb/styles/voice.md") or len(md_store.read_text("kb/styles/voice.md").strip()) < 90):
        recommendations.append(
            NextActionRecommendation(
                action_id="setup_voice",
                title="Choose your story's Voice Profile",
                reason="No detailed Voice Sheet or anchor Style Exemplar is configured yet.",
                workflow="interactive_lab:voice",
                priority=20,
            )
        )

    # 3. Scenes flagged for continuity check after a retcon/steer
    scenes = kb.list_scenes()
    flagged = [s for s in scenes if s.needs_continuity_check]
    if flagged:
        first = flagged[0]
        recommendations.append(
            NextActionRecommendation(
                action_id="review_continuity_flag",
                title=f"Re-check continuity on Ch {first.chapter_number} Scene {first.scene_number} ({first.title})",
                reason=f"{len(flagged)} scene(s) were flagged after an upstream revision or steering patch.",
                workflow="scene_pipeline",
                target_id=first.id,
                priority=15,
                details={"flagged_count": len(flagged)},
            )
        )

    # 4. Scenes awaiting review or needing revision
    pending_review = [s for s in scenes if s.status in ("awaiting_review", "needs_revision")]
    if pending_review:
        sc = pending_review[0]
        recommendations.append(
            NextActionRecommendation(
                action_id="review_draft_scene",
                title=f"Review Ch {sc.chapter_number} Scene {sc.scene_number}: {sc.title}",
                reason=f"Scene is currently '{sc.status}'.",
                workflow="scene_pipeline",
                target_id=sc.id,
                priority=25,
            )
        )

    # 5. Unlearned writer edits
    if delivered_scene_ids:
        recommendations.append(
            NextActionRecommendation(
                action_id="learn_from_edits",
                title="Learn style rules from your recent scene edits",
                reason=f"{len(delivered_scene_ids)} delivered scene snapshot(s) are ready for edit-learning.",
                workflow="edit_learning",
                target_id=delivered_scene_ids[0],
                priority=30,
            )
        )

    # 6. Overdue promises
    promises = kb.list_promises()
    open_promises = [p for p in promises if p.status in ("planted", "advancing")]
    oldest_open = open_promises[0] if open_promises else None

    # 7. Default next step: draft next scene or plan next chapter
    draft_scenes = [s for s in scenes if s.status == "draft"]
    if draft_scenes:
        sc = draft_scenes[0]
        recommendations.append(
            NextActionRecommendation(
                action_id="draft_next_scene",
                title=f"Draft Ch {sc.chapter_number} Scene {sc.scene_number}: {sc.title}",
                reason="Next planned scene is ready for rough-draft expansion.",
                workflow="scene_pipeline",
                target_id=sc.id,
                priority=40,
            )
        )
    elif scenes:
        recommendations.append(
            NextActionRecommendation(
                action_id="continue_serial",
                title="Plan or continue the next chapter",
                reason="All existing scenes are accepted.",
                workflow="continue",
                priority=45,
            )
        )
    else:
        recommendations.append(
            NextActionRecommendation(
                action_id="develop_or_plan",
                title="Develop premise or plan Chapter 1 beats",
                reason="No scenes exist in the project yet.",
                workflow="interactive_lab:develop",
                priority=35,
            )
        )

    recommendations.sort(key=lambda r: r.priority)
    return {
        "recommended": recommendations[0].__dict__ if recommendations else None,
        "all_actions": [r.__dict__ for r in recommendations],
        "stats": {
            "chapters": len(kb.list_chapters()),
            "scenes_total": len(scenes),
            "scenes_accepted": sum(1 for s in scenes if s.status == "accepted"),
            "scenes_flagged": len(flagged),
            "open_promises": len(open_promises),
            "oldest_open_promise": oldest_open.model_dump() if oldest_open else None,
            "external_sync_drifts": len(drifts),
        },
    }
