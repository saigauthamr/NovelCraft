"""Derived Chapter Card serialization, parsing, and SHA-256 staleness detection."""

from __future__ import annotations

import re

from novelcraft.domain.models import ChapterCard, sha256_text

HASH_COMMENT_RE = re.compile(r"<!--\s*source-hash:\s*([a-f0-9]+)\s*-->", re.I)


def build_chapter_card_markdown(card: ChapterCard) -> str:
    lines = [
        f"<!-- source-hash: {card.source_hash} -->",
        f"# Chapter {card.chapter_number} Card · {card.title}",
        "",
        "## Summary",
        card.summary.strip(),
        "",
    ]
    if card.characters_present:
        lines.append("## Characters Present")
        lines.extend(f"- {c}" for c in card.characters_present)
        lines.append("")
    if card.promises_moved:
        lines.append("## Promises Moved")
        lines.extend(f"- {p}" for p in card.promises_moved)
        lines.append("")
    if card.open_hooks:
        lines.append("## Open Hooks")
        lines.extend(f"- {h}" for h in card.open_hooks)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def parse_chapter_card(markdown: str, chapter_number: int = 0) -> ChapterCard:
    m_hash = HASH_COMMENT_RE.search(markdown)
    source_hash = m_hash.group(1) if m_hash else ""
    m_title = re.search(r"^#\s+Chapter\s+(\d+)\s+Card\s*[·:-]\s*(.+)$", markdown, re.M)
    ch_num = int(m_title.group(1)) if m_title else chapter_number
    title = m_title.group(2).strip() if m_title else f"Chapter {ch_num}"

    def _section(name: str) -> str:
        m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
        return m.group(1).strip() if m else ""

    def _bullets(name: str) -> list[str]:
        return [
            line.lstrip("-* ").strip()
            for line in _section(name).splitlines()
            if line.strip().startswith(("-", "*"))
        ]

    return ChapterCard(
        chapter_number=ch_num,
        title=title,
        source_hash=source_hash,
        summary=_section("Summary"),
        characters_present=_bullets("Characters Present"),
        promises_moved=_bullets("Promises Moved"),
        open_hooks=_bullets("Open Hooks"),
    )


def is_card_stale(card_markdown: str | None, chapter_prose: str) -> bool:
    if not card_markdown:
        return True
    parsed = parse_chapter_card(card_markdown)
    return parsed.source_hash != sha256_text(chapter_prose)
