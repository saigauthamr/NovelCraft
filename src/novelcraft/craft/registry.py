"""Structured Craft Registry loader with stage filtering and DeliberateOverride support."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from novelcraft.domain.models import CraftCheck, CraftLanguageLevel, DeliberateOverride

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent / "registry" / "craft_registry.json"


class CraftRegistry:
    """In-memory accessor for vendored craft frameworks, Check IDs, and stage mappings."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data
        self._checks: dict[str, CraftCheck] = {
            cid: CraftCheck(
                id=cid,
                framework=item["framework"],
                stage_tags=list(item.get("stage_tags") or []),
                title=item.get("title", cid),
                prompt=item["prompt"],
                plain_explanation=item.get("plain_explanation", item["prompt"]),
            )
            for cid, item in data.get("checks", {}).items()
        }
        self._stage_map: dict[str, list[str]] = dict(data.get("stage_map", {}))
        self._frameworks: dict[str, dict[str, Any]] = dict(data.get("frameworks", {}))

    @classmethod
    def load_default(cls, path: Path | None = None) -> CraftRegistry:
        target = path or DEFAULT_REGISTRY_PATH
        raw = json.loads(target.read_text(encoding="utf-8"))
        return cls(raw)

    @property
    def check_count(self) -> int:
        return len(self._checks)

    @property
    def framework_count(self) -> int:
        return len(self._frameworks)

    @property
    def prose_craft_guidance(self) -> str:
        return str(self._data.get("prose_craft_guidance", ""))

    @property
    def prose_ai_tells_guidance(self) -> str:
        return str(self._data.get("prose_ai_tells_guidance", ""))

    def get_check(self, check_id: str) -> CraftCheck | None:
        return self._checks.get(check_id)

    def list_frameworks(self) -> list[dict[str, Any]]:
        return list(self._frameworks.values())

    def checks_for_stage(
        self,
        stage: str,
        *,
        overrides: list[DeliberateOverride] | None = None,
        chapter_id: str | None = None,
        scene_id: str | None = None,
    ) -> tuple[list[CraftCheck], list[DeliberateOverride]]:
        """Return active CraftChecks for ``stage`` and any DeliberateOverrides that matched."""
        ids = self._stage_map.get(stage, [])
        active_overrides: dict[str, DeliberateOverride] = {}
        for ov in overrides or []:
            if ov.scope == "project":
                active_overrides[ov.check_id] = ov
            elif ov.scope == "chapter" and chapter_id and ov.target_id == chapter_id:
                active_overrides[ov.check_id] = ov
            elif ov.scope == "scene" and scene_id and ov.target_id == scene_id:
                active_overrides[ov.check_id] = ov

        active: list[CraftCheck] = []
        suppressed: list[DeliberateOverride] = []
        for cid in ids:
            chk = self._checks.get(cid)
            if not chk:
                continue
            if cid in active_overrides:
                suppressed.append(active_overrides[cid])
            else:
                active.append(chk)
        return active, suppressed

    def format_checks_for_prompt(
        self,
        stage: str,
        *,
        craft_language: CraftLanguageLevel = "plain",
        overrides: list[DeliberateOverride] | None = None,
        chapter_id: str | None = None,
        scene_id: str | None = None,
        max_checks: int = 30,
    ) -> str:
        active, suppressed = self.checks_for_stage(
            stage, overrides=overrides, chapter_id=chapter_id, scene_id=scene_id
        )
        lines: list[str] = [f"Craft Checks for stage `{stage}` (craft-language: {craft_language}):"]
        for chk in active[:max_checks]:
            lines.append(f"- `{chk.id}`: {chk.prompt}")
        if suppressed:
            lines.append("Deliberate Overrides (DO NOT flag as defects):")
            for ov in suppressed:
                lines.append(f"- `{ov.check_id}` (deliberate): {ov.reason}")
        return "\n".join(lines)
