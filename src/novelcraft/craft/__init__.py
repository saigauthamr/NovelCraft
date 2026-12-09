"""Vendored Craft Registry and zero-LLM deterministic fiction checkers."""

from novelcraft.craft.adopt import AdoptScanResult, scan_existing_project, write_provenance
from novelcraft.craft.cards import build_chapter_card_markdown, is_card_stale, parse_chapter_card
from novelcraft.craft.check_text import run_text_checks
from novelcraft.craft.diff import EditDiffSummary, diff_delivered_vs_edited
from novelcraft.craft.habits import HabitReport, analyze_prose_habits
from novelcraft.craft.inspector import NextActionRecommendation, inspect_project
from novelcraft.craft.registry import CraftRegistry

__all__ = [
    "AdoptScanResult",
    "CraftRegistry",
    "EditDiffSummary",
    "HabitReport",
    "NextActionRecommendation",
    "analyze_prose_habits",
    "build_chapter_card_markdown",
    "diff_delivered_vs_edited",
    "inspect_project",
    "is_card_stale",
    "parse_chapter_card",
    "run_text_checks",
    "scan_existing_project",
    "write_provenance",
]
