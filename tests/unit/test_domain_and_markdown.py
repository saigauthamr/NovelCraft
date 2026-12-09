"""Unit tests for Issue 02: domain models, AGENTS.md parser, jailed Markdown & Git storage."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from novelcraft.domain import Chapter, OwnershipPreset, Promise, Scene
from novelcraft.storage.markdown import MarkdownProjectStore, PathEscapeError
from novelcraft.storage.storyblock import parse_ownership_preset, update_agents_settings


def test_agents_settings_round_trip_preserves_user_prose() -> None:
    original = (
        "# Project instructions\n\n"
        "Custom rule that must remain untouched.\n\n"
        "<!-- story-project:start v2 -->\n"
        "## Story project\n\n"
        "<!-- story-settings:start -->\n"
        "| setting | value |\n"
        "| --- | --- |\n"
        "| preset | custom |\n"
        "| plan | writer |\n"
        "| draft | ai |\n"
        "| revise | ai |\n"
        "| craft-language | none |\n"
        "| check-in | chapter |\n"
        "<!-- story-settings:end -->\n\n"
        "Footer notes stay intact.\n"
        "<!-- story-project:end -->\n"
    )
    parsed = parse_ownership_preset(original)
    assert parsed is not None
    assert parsed.plan == "writer"
    assert parsed.draft == "ai"
    assert parsed.craft_language == "none"

    updated_preset = parsed.model_copy(update={"check_in": "scene", "craft_language": "plain"})
    updated = update_agents_settings(original, updated_preset)
    assert "Custom rule that must remain untouched." in updated
    assert "Footer notes stay intact." in updated
    reparsed = parse_ownership_preset(updated)
    assert reparsed is not None
    assert reparsed.check_in == "scene"
    assert reparsed.craft_language == "plain"


def test_markdown_store_path_jail_blocks_escape(tmp_path: Path) -> None:
    store = MarkdownProjectStore(tmp_path / "story")
    store.scaffold("Test Story")

    with pytest.raises(PathEscapeError):
        store.resolve_safe_path("../outside.md")
    with pytest.raises(PathEscapeError):
        store.resolve_safe_path("/etc/passwd")


def test_scaffold_assembly_promises_and_sync_drift(tmp_path: Path) -> None:
    store = MarkdownProjectStore(tmp_path / "story")
    created = store.scaffold("Iron Harbor", OwnershipPreset(plan="writer", draft="ai", revise="ai"))
    assert "AGENTS.md" in created
    assert store.get_ownership().plan == "writer"

    # Write two scenes and assemble chapter
    ch = Chapter(project_id="p1", number=1, title="Harbor Fog")
    s1 = Scene(
        project_id="p1",
        chapter_number=1,
        scene_number=1,
        global_seq=1,
        title="Pier Seven",
        status="accepted",
        prose="Fog rolled over the pilings.",
    )
    s2 = Scene(
        project_id="p1",
        chapter_number=1,
        scene_number=2,
        global_seq=2,
        title="The Signal Lamp",
        status="accepted",
        prose="A green lantern blinked twice.",
    )
    store.write_scene(s1)
    store.write_scene(s2)
    rel, _ = store.assemble_chapter(ch, [s2, s1])
    assembled = store.read_text(rel)
    assert "<!-- status: draft -->" not in assembled
    assert "Fog rolled over the pilings.\n\n---\n\nA green lantern blinked twice." in assembled

    # Promise ledger round trip
    store.write_promise_ledger(
        [
            Promise(
                project_id="p1",
                code="P01",
                description="Green lantern signal",
                planted_in="Ch 1",
                advances="Ch 2",
                payoff="Ch 5",
                status="planted",
            )
        ]
    )
    loaded_promises = store.read_promise_ledger("p1")
    assert len(loaded_promises) == 1
    assert loaded_promises[0].description == "Green lantern signal"
    assert loaded_promises[0].status == "planted"

    # Sync drift detection
    baseline = store.compute_all_hashes()
    assert store.detect_sync_drift(baseline) == []

    store.write_text("kb/characters/mara.md", "# Mara\nSmuggler.\n")
    store.write_text("kb/vocab.md", "# Vocabulary\n\n## Avoid\n- suddenly\n")
    drifts = {d.rel_path: d.status for d in store.detect_sync_drift(baseline)}
    assert drifts["kb/characters/mara.md"] == "added"
    assert drifts["kb/vocab.md"] == "modified"
    _, avoided = store.read_vocab()
    assert "suddenly" in avoided


def test_optional_git_auto_commit(tmp_path: Path) -> None:
    repo = tmp_path / "git-story"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Writer"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "writer@example.com"], check=True)

    store = MarkdownProjectStore(repo)
    store.scaffold("Git Novel")
    # Untracked file should NOT be swept into our targeted commit
    (repo / "scratch-notes.txt").write_text("keep untracked", encoding="utf-8")

    sha = store.git_commit_paths(["AGENTS.md", "kb/vocab.md"], "Initial scaffold")
    assert sha is not None and len(sha) == 40
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "?? scratch-notes.txt" in status
