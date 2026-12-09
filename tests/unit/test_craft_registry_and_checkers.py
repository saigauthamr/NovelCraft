"""Unit tests for Issue 05: Vendored Craft Registry and zero-LLM deterministic checkers."""

from __future__ import annotations

import zipfile
from pathlib import Path

from novelcraft.craft import (
    CraftRegistry,
    analyze_prose_habits,
    build_chapter_card_markdown,
    diff_delivered_vs_edited,
    inspect_project,
    is_card_stale,
    parse_chapter_card,
    run_text_checks,
    scan_existing_project,
    write_provenance,
)
from novelcraft.domain import ChapterCard, DeliberateOverride, Scene, sha256_text
from novelcraft.kb import InMemoryKnowledgeBase
from novelcraft.storage.markdown import MarkdownProjectStore


def test_vendored_craft_registry_and_deliberate_overrides() -> None:
    reg = CraftRegistry.load_default()
    assert reg.check_count > 200
    assert reg.framework_count >= 60

    draft_checks, suppressed = reg.checks_for_stage("story-draft")
    assert len(draft_checks) > 10
    assert suppressed == []

    first_id = draft_checks[0].id
    ov = DeliberateOverride(
        project_id="p1",
        check_id=first_id,
        scope="project",
        reason="Intentional stylized opening",
    )
    active_after, suppressed_after = reg.checks_for_stage("story-draft", overrides=[ov])
    assert all(c.id != first_id for c in active_after)
    assert len(suppressed_after) == 1
    prompt_txt = reg.format_checks_for_prompt("story-draft", overrides=[ov])
    assert "Deliberate Overrides" in prompt_txt
    assert first_id in prompt_txt


def test_habits_and_text_checks() -> None:
    prose = (
        "He felt cold as his chest tightened like a drum.\n"
        "She did not look back, a testament to unspoken understanding.\n"
        "The suddenly loud bell rang [pending major].\n"
    )
    habit_report = analyze_prose_habits(prose)
    assert habit_report.counts["body_reports"] >= 1
    assert habit_report.counts["ai_cliches"] >= 1
    assert habit_report.counts["filter_verbs"] >= 1
    assert habit_report.total_hits >= 4
    assert any(f.category == "habits" for f in habit_report.findings)

    text_findings = run_text_checks(prose, avoided_terms=["suddenly"], min_words=50)
    cats = {f.category for f in text_findings}
    assert "vocab" in cats
    assert "prose" in cats


def test_chapter_cards_diff_and_adopt_office_files(tmp_path: Path) -> None:
    prose = "Fog rolled over the quay.\n\nMara checked the compass."
    card = ChapterCard(
        chapter_number=1,
        title="Harbor Fog",
        source_hash=sha256_text(prose),
        summary="Mara arrives at Pier Seven.",
        characters_present=["Mara"],
        promises_moved=["P01"],
    )
    md = build_chapter_card_markdown(card)
    parsed = parse_chapter_card(md)
    assert parsed.title == "Harbor Fog"
    assert parsed.characters_present == ["Mara"]
    assert is_card_stale(md, prose) is False
    assert is_card_stale(md, prose + " Extra sentence.") is True

    # Diff analyzer
    diff = diff_delivered_vs_edited(
        "Paragraph one has a lot of extra filler words that slow the pace down.\n\nParagraph two stays.",
        "Paragraph one is crisp.\n\nParagraph two stays.\n\nParagraph three adds a hook.",
    )
    assert diff.changed is True
    assert diff.counts_by_kind["tightened"] == 1
    assert diff.counts_by_kind["added"] == 1

    # Adopt scanner with minimal .docx & .xlsx fixtures
    story_dir = tmp_path / "legacy"
    story_dir.mkdir()
    (story_dir / "ch1.md").write_text("# Ch 1\nHello world.", encoding="utf-8")

    docx_path = story_dir / "notes.docx"
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Hello from Word</w:t></w:r></w:p></w:body></w:document>",
        )

    xlsx_path = story_dir / "bible.xlsx"
    with zipfile.ZipFile(xlsx_path, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Character</t></si><si><t>Mara</t></si></sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row></sheetData></worksheet>',
        )

    scan = scan_existing_project(story_dir)
    by_rel = {d.rel_path: d for d in scan.documents}
    assert "Hello from Word" in by_rel["notes.docx"].text
    assert "Character | Mara" in by_rel["bible.xlsx"].text
    prov = write_provenance(story_dir, scan)
    assert prov.exists() and "notes.docx" in prov.read_text(encoding="utf-8")


def test_inspector_story_next_priorities(tmp_path: Path) -> None:
    md_store = MarkdownProjectStore(tmp_path / "story")
    md_store.scaffold("Test Story")
    kb = InMemoryKnowledgeBase("p1")
    kb.upsert_scene(
        Scene(
            id="sc_1",
            project_id="p1",
            chapter_number=1,
            scene_number=1,
            global_seq=1,
            title="Flagged Scene",
            status="accepted",
            needs_continuity_check=True,
        )
    )
    report = inspect_project(md_store=md_store, kb=kb)
    assert report["recommended"]["action_id"] == "review_continuity_flag"
    assert report["stats"]["scenes_flagged"] == 1
