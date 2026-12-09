"""Parser and surgical updater for fiction-craft-skills AGENTS.md settings blocks."""

from __future__ import annotations

import re
from pathlib import Path

from novelcraft.domain.models import OwnershipPreset

SETTINGS_START = "<!-- story-settings:start -->"
SETTINGS_END = "<!-- story-settings:end -->"
PROJECT_START_RE = re.compile(r"<!--\s*story-project:start(?:\s+v\d+)?\s*-->")
PROJECT_END = "<!-- story-project:end -->"


def parse_ownership_preset(markdown_text: str) -> OwnershipPreset | None:
    """Extract OwnershipPreset from an AGENTS.md story-settings block if present."""
    start_idx = markdown_text.find(SETTINGS_START)
    end_idx = markdown_text.find(SETTINGS_END)
    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        return None

    block = markdown_text[start_idx + len(SETTINGS_START) : end_idx]
    values: dict[str, str] = {}
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        parts = [p.strip() for p in stripped.strip("|").split("|")]
        if len(parts) < 2:
            continue
        key, val = parts[0].lower(), parts[1].lower()
        if key in ("setting", "---") or set(key) <= {"-", ":"}:
            continue
        values[key] = val

    if not values:
        return None

    return OwnershipPreset(
        preset=values.get("preset", "custom"),
        plan="writer" if values.get("plan") == "writer" else "ai",
        draft="writer" if values.get("draft") == "writer" else "ai",
        revise="writer" if values.get("revise") == "writer" else "ai",
        craft_language=(
            values["craft-language"]
            if values.get("craft-language") in ("none", "plain", "full")
            else "plain"
        ),  # type: ignore[arg-type]
        check_in=(
            values["check-in"]
            if values.get("check-in") in ("scene", "chapter", "arc")
            else "chapter"
        ),  # type: ignore[arg-type]
    )


def render_settings_table(preset: OwnershipPreset) -> str:
    return "\n".join(
        [
            SETTINGS_START,
            "| setting | value |",
            "| --- | --- |",
            f"| preset | {preset.preset} |",
            f"| plan | {preset.plan} |",
            f"| draft | {preset.draft} |",
            f"| revise | {preset.revise} |",
            f"| craft-language | {preset.craft_language} |",
            f"| check-in | {preset.check_in} |",
            SETTINGS_END,
        ]
    )


def update_agents_settings(markdown_text: str, preset: OwnershipPreset) -> str:
    """Update only the story-settings table inside AGENTS.md, preserving everything else byte-for-byte."""
    rendered = render_settings_table(preset)
    start_idx = markdown_text.find(SETTINGS_START)
    end_idx = markdown_text.find(SETTINGS_END)
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        return markdown_text[:start_idx] + rendered + markdown_text[end_idx + len(SETTINGS_END) :]

    # No existing block — append cleanly
    prefix = markdown_text.rstrip()
    section = f"\n\n<!-- story-project:start v2 -->\n## Story project\n\n{rendered}\n{PROJECT_END}\n"
    if not prefix:
        return f"# Project instructions{section}"
    return prefix + section


def read_project_ownership(project_root: Path) -> OwnershipPreset:
    agents_file = project_root / "AGENTS.md"
    if not agents_file.exists():
        return OwnershipPreset()
    parsed = parse_ownership_preset(agents_file.read_text(encoding="utf-8"))
    return parsed or OwnershipPreset()
