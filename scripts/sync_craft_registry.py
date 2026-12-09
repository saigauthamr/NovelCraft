#!/usr/bin/env python3
"""Compile and validate NovelCraft's vendored Craft Registry from a local fiction-craft-skills checkout.

Usage:
    uv run python scripts/sync_craft_registry.py --source /path/to/fiction-craft-skills
    uv run python scripts/sync_craft_registry.py --check
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

CONTRACT_PREFIXES = (
    "plot-",
    "character-",
    "magic-",
    "worldbuilding-",
    "foundations-",
    "scene-",
    "show-dont-tell",
    "viewpoint-and-tense",
    "prose-",
)
ID_RE = re.compile(r"^[a-z]+\.[a-z]+\.\d{2}$")
ITEM_RE = re.compile(r"^- `([^`]+)` (.+)$")

DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "src" / "novelcraft" / "craft" / "registry" / "craft_registry.json"


def parse_frontmatter(text: str) -> dict[str, str]:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    return dict(re.findall(r"^([a-z-]+):\s*(.*)$", m.group(1), re.M))


def extract_checks_section(text: str) -> str | None:
    m = re.search(r"^## Checks\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1) if m else None


def compile_from_source(source_root: Path) -> dict[str, Any]:
    skills_dir = source_root / "skills"
    map_file = source_root / "scripts" / "check-map.txt"
    if not skills_dir.is_dir() or not map_file.is_file():
        raise FileNotFoundError(f"Expected skills/ and scripts/check-map.txt inside {source_root}")

    checks: dict[str, dict[str, Any]] = {}
    frameworks: dict[str, dict[str, Any]] = {}

    for md in sorted(skills_dir.glob("*/SKILL.md")):
        skill = md.parent.name
        text = md.read_text(encoding="utf-8")
        if not skill.startswith(CONTRACT_PREFIXES):
            continue
        fm = parse_frontmatter(text)
        frameworks[skill] = {
            "id": skill,
            "name": fm.get("name", skill),
            "description": fm.get("description", "").strip(),
            "check_ids": [],
        }
        section = extract_checks_section(text)
        if not section:
            continue
        for line in section.splitlines():
            if not line.startswith("- "):
                continue
            m = ITEM_RE.match(line)
            if not m or not ID_RE.match(m.group(1)):
                continue
            cid, body = m.group(1), m.group(2).strip()
            checks[cid] = {
                "id": cid,
                "framework": skill,
                "title": cid,
                "prompt": body,
                "stage_tags": [],
            }
            frameworks[skill]["check_ids"].append(cid)

    stage_map: dict[str, list[str]] = {}
    for raw in map_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        head, _, rest = line.partition(":")
        stage_key = head.strip()
        patterns = rest.replace(",", " ").split()
        expanded: list[str] = []
        for pat in patterns:
            if pat.endswith(".*"):
                prefix = pat[:-1]
                hits = sorted(cid for cid in checks if cid.startswith(prefix))
            elif pat in checks:
                hits = [pat]
            else:
                hits = []
            for cid in hits:
                if cid not in expanded:
                    expanded.append(cid)
                if stage_key not in checks[cid]["stage_tags"]:
                    checks[cid]["stage_tags"].append(stage_key)
        stage_map[stage_key] = expanded

    prose_craft_md = (skills_dir / "prose-craft" / "SKILL.md").read_text(encoding="utf-8") if (skills_dir / "prose-craft" / "SKILL.md").exists() else ""
    ai_tells_md = (skills_dir / "prose-ai-tells" / "SKILL.md").read_text(encoding="utf-8") if (skills_dir / "prose-ai-tells" / "SKILL.md").exists() else ""

    return {
        "schema_version": 1,
        "source": "fiction-craft-skills",
        "check_count": len(checks),
        "framework_count": len(frameworks),
        "checks": checks,
        "frameworks": frameworks,
        "stage_map": stage_map,
        "prose_craft_guidance": prose_craft_md[:12000],
        "prose_ai_tells_guidance": ai_tells_md[:12000],
    }


def validate_registry(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    checks = data.get("checks", {})
    stage_map = data.get("stage_map", {})
    if not checks:
        errors.append("Registry contains zero checks.")
    for stage, ids in stage_map.items():
        for cid in ids:
            if cid not in checks:
                errors.append(f"stage '{stage}' references missing check '{cid}'")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync or validate NovelCraft's vendored Craft Registry.")
    parser.add_argument("--source", type=Path, help="Path to local fiction-craft-skills repo.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output JSON registry path.")
    parser.add_argument("--check", action="store_true", help="Validate existing vendored registry without writing.")
    args = parser.parse_args()

    if args.check:
        if not args.output.is_file():
            print(f"ERROR: Registry file not found: {args.output}", file=sys.stderr)
            return 1
        data = json.loads(args.output.read_text(encoding="utf-8"))
        errs = validate_registry(data)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"Craft Registry valid: {data['check_count']} checks across {data['framework_count']} frameworks.")
        return 0

    if not args.source:
        parser.error("--source is required unless --check is passed")
    data = compile_from_source(args.source)
    errs = validate_registry(data)
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {data['check_count']} checks across {data['framework_count']} frameworks to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
