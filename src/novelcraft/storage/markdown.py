"""Jailed Markdown & optional Git storage compatible with fiction-craft-skills."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from novelcraft.domain.models import (
    Chapter,
    OwnershipPreset,
    Promise,
    Scene,
    sha256_text,
    slugify,
)
from novelcraft.storage.storyblock import read_project_ownership, update_agents_settings


class PathEscapeError(ValueError):
    """Raised when a relative path attempts to escape the Project's root directory."""


@dataclass(frozen=True)
class SyncDrift:
    rel_path: str
    status: str  # "modified" | "added" | "deleted"
    current_hash: str | None
    previous_hash: str | None


SCAFFOLD_DIRS = (
    "kb/characters",
    "kb/world",
    "kb/timeline",
    "kb/canon",
    "kb/styles",
    "kb/samples",
    "kb/issues",
    "work/spec",
    "work/beats",
    "work/drafts",
    "work/drafts/scenes",
    "work/cards",
    "work/critique-reports",
    "work/brainstorm",
    "work/adopt",
)

SCENE_SEPARATOR = "\n\n---\n\n"


class MarkdownProjectStore:
    """Manages a single Project's Markdown files on disk with strict path jailing."""

    def __init__(self, root_path: Path) -> None:
        self.root_path = root_path.expanduser().resolve()

    def resolve_safe_path(self, rel_path: str | Path) -> Path:
        raw = Path(rel_path)
        if raw.is_absolute():
            raise PathEscapeError(f"Absolute path not permitted: {rel_path}")
        candidate = (self.root_path / raw).resolve()
        try:
            candidate.relative_to(self.root_path)
        except ValueError as exc:
            raise PathEscapeError(f"Path escapes project root: {rel_path}") from exc
        return candidate

    def scaffold(self, title: str, preset: OwnershipPreset | None = None) -> list[str]:
        """Create standard fiction-craft-skills-compatible directory layout without overwriting existing files."""
        self.root_path.mkdir(parents=True, exist_ok=True)
        created: list[str] = []
        for rel_dir in SCAFFOLD_DIRS:
            (self.root_path / rel_dir).mkdir(parents=True, exist_ok=True)

        ownership = preset or OwnershipPreset()
        agents_path = self.root_path / "AGENTS.md"
        if not agents_path.exists():
            agents_path.write_text(
                update_agents_settings(f"# {title}\n", ownership),
                encoding="utf-8",
            )
            created.append("AGENTS.md")

        claude_path = self.root_path / "CLAUDE.md"
        if not claude_path.exists():
            claude_path.write_text("@AGENTS.md\n", encoding="utf-8")
            created.append("CLAUDE.md")

        defaults: dict[str, str] = {
            "kb/vocab.md": "# Vocabulary\n\n## Canonical terms\n\n## Avoid\n",
            "kb/styles/voice.md": f"# Voice Sheet — {title}\n\n- **Viewpoint:** close third person\n- **Tense:** past\n",
            "work/spec/story-spec.md": f"# Story Spec — {title}\n\n## Premise\n\n## Promises\n",
            "work/spec/promise-ledger.md": "# Promise Ledger\n\n| Promise | Where planted | Advances | Payoff | Status |\n| --- | --- | --- | --- | --- |\n",
        }
        for rel, content in defaults.items():
            target = self.resolve_safe_path(rel)
            if not target.exists():
                target.write_text(content, encoding="utf-8")
                created.append(rel)
        return created

    def read_text(self, rel_path: str) -> str:
        path = self.resolve_safe_path(rel_path)
        return path.read_text(encoding="utf-8")

    def write_text(self, rel_path: str, content: str) -> str:
        path = self.resolve_safe_path(rel_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return sha256_text(content)

    def exists(self, rel_path: str) -> bool:
        return self.resolve_safe_path(rel_path).exists()

    def get_ownership(self) -> OwnershipPreset:
        return read_project_ownership(self.root_path)

    def save_ownership(self, preset: OwnershipPreset) -> str:
        current = self.read_text("AGENTS.md") if self.exists("AGENTS.md") else ""
        updated = update_agents_settings(current, preset)
        return self.write_text("AGENTS.md", updated)

    # ------------------------------------------------------------------ Scenes & Chapters
    @staticmethod
    def scene_rel_path(chapter_number: int, scene_number: int, title: str) -> str:
        return f"work/drafts/scenes/chapter-{chapter_number:03d}-scene-{scene_number:02d}-{slugify(title)}.md"

    @staticmethod
    def chapter_rel_path(chapter_number: int, slug: str) -> str:
        return f"work/drafts/chapter-{chapter_number}-{slug}.md"

    def write_scene(self, scene: Scene) -> tuple[str, str]:
        rel = self.scene_rel_path(scene.chapter_number, scene.scene_number, scene.title)
        header = ""
        if scene.status != "accepted":
            header = f"<!-- status: {scene.status} -->\n\n"
        body = f"{header}{scene.prose.strip()}\n"
        digest = self.write_text(rel, body)
        return rel, digest

    def assemble_chapter(self, chapter: Chapter, scenes: list[Scene]) -> tuple[str, str]:
        ordered = sorted(scenes, key=lambda s: s.scene_number)
        rel = self.chapter_rel_path(chapter.number, chapter.slug)
        all_accepted = all(s.status == "accepted" for s in ordered) and bool(ordered)
        parts: list[str] = []
        if not all_accepted:
            parts.append("<!-- status: draft -->\n")
        parts.append(f"# Chapter {chapter.number}: {chapter.title}\n")
        scene_bodies = [s.prose.strip() for s in ordered if s.prose.strip()]
        content = "\n".join(parts) + "\n" + SCENE_SEPARATOR.join(scene_bodies) + "\n"
        digest = self.write_text(rel, content)
        return rel, digest

    # ------------------------------------------------------------------ Promise Ledger
    def read_promise_ledger(self, project_id: str) -> list[Promise]:
        rel = "work/spec/promise-ledger.md"
        if not self.exists(rel):
            return []
        text = self.read_text(rel)
        promises: list[Promise] = []
        idx = 1
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("|"):
                cols = [c.strip() for c in stripped.strip("|").split("|")]
                if len(cols) >= 5 and cols[0].lower() != "promise" and not set(cols[0]) <= {"-", ":"}:
                    raw_status = cols[4].lower()
                    status = (
                        raw_status
                        if raw_status in ("planned", "planted", "advancing", "paid", "dropped")
                        else "planted"
                    )
                    promises.append(
                        Promise(
                            project_id=project_id,
                            code=f"P{idx:02d}",
                            description=cols[0],
                            planted_in=cols[1],
                            advances=cols[2],
                            payoff=cols[3],
                            status=status,  # type: ignore[arg-type]
                        )
                    )
                    idx += 1
            elif stripped.startswith("- P") and "|" in stripped:
                # Alternate bullet format: - P03 | planted ch2 | open | description
                parts = [p.strip() for p in stripped.lstrip("- ").split("|")]
                if len(parts) >= 4:
                    raw_status = parts[2].lower()
                    mapped = "planted" if raw_status == "open" else raw_status
                    status = (
                        mapped
                        if mapped in ("planned", "planted", "advancing", "paid", "dropped")
                        else "planted"
                    )
                    promises.append(
                        Promise(
                            project_id=project_id,
                            code=parts[0],
                            planted_in=parts[1],
                            status=status,  # type: ignore[arg-type]
                            description=parts[3],
                        )
                    )
        return promises

    def write_promise_ledger(self, promises: list[Promise]) -> str:
        lines = [
            "# Promise Ledger",
            "",
            "| Promise | Where planted | Advances | Payoff | Status |",
            "| --- | --- | --- | --- | --- |",
        ]
        for p in promises:
            lines.append(
                f"| {p.description} | {p.planted_in} | {p.advances} | {p.payoff} | {p.status.capitalize()} |"
            )
        return self.write_text("work/spec/promise-ledger.md", "\n".join(lines) + "\n")

    # ------------------------------------------------------------------ Vocabulary
    def read_vocab(self) -> tuple[list[str], list[str]]:
        if not self.exists("kb/vocab.md"):
            return [], []
        text = self.read_text("kb/vocab.md")
        preferred: list[str] = []
        avoided: list[str] = []
        section = "preferred"
        for line in text.splitlines():
            low = line.strip().lower()
            if low.startswith("#"):
                if "avoid" in low or "ban" in low:
                    section = "avoided"
                else:
                    section = "preferred"
            elif low.startswith(("-", "*")):
                item = re.sub(r"^[-*]\s+", "", line.strip()).strip("`*")
                if not item:
                    continue
                term = item.split(":")[0].split("—")[0].strip()
                if section == "avoided":
                    avoided.append(term)
                else:
                    preferred.append(term)
        return preferred, avoided

    # ------------------------------------------------------------------ Sync Hash Scanning
    def list_tracked_markdown_files(self) -> list[str]:
        tracked: list[str] = []
        for top in ("kb", "work"):
            base = self.root_path / top
            if not base.exists():
                continue
            for path in sorted(base.rglob("*.md")):
                rel = path.relative_to(self.root_path).as_posix()
                if "/_previous/" in f"/{rel}" or "/_delivered/" in f"/{rel}":
                    continue
                tracked.append(rel)
        if (self.root_path / "AGENTS.md").exists():
            tracked.append("AGENTS.md")
        return sorted(set(tracked))

    def compute_all_hashes(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for rel in self.list_tracked_markdown_files():
            result[rel] = sha256_text(self.read_text(rel))
        return result

    def detect_sync_drift(self, recorded_hashes: dict[str, str]) -> list[SyncDrift]:
        current = self.compute_all_hashes()
        drifts: list[SyncDrift] = []
        for rel, digest in current.items():
            prev = recorded_hashes.get(rel)
            if prev is None:
                drifts.append(SyncDrift(rel_path=rel, status="added", current_hash=digest, previous_hash=None))
            elif prev != digest:
                drifts.append(SyncDrift(rel_path=rel, status="modified", current_hash=digest, previous_hash=prev))
        for rel, prev in recorded_hashes.items():
            if rel not in current:
                drifts.append(SyncDrift(rel_path=rel, status="deleted", current_hash=None, previous_hash=prev))
        return sorted(drifts, key=lambda d: d.rel_path)

    # ------------------------------------------------------------------ Optional Git Auto-Commit
    def is_git_repo(self) -> bool:
        return (self.root_path / ".git").exists()

    def git_commit_paths(self, rel_paths: list[str], message: str) -> str | None:
        """Stage and commit only the specified relative paths inside the Project's Git repo."""
        if not rel_paths or not self.is_git_repo():
            return None
        safe_paths = [str(self.resolve_safe_path(p).relative_to(self.root_path)) for p in rel_paths]
        subprocess.run(
            ["git", "-C", str(self.root_path), "add", "--", *safe_paths],
            check=True,
            capture_output=True,
            text=True,
        )
        diff_check = subprocess.run(
            ["git", "-C", str(self.root_path), "diff", "--cached", "--quiet", "--", *safe_paths],
            capture_output=True,
            text=True,
        )
        if diff_check.returncode == 0:
            return None
        subprocess.run(
            ["git", "-C", str(self.root_path), "commit", "-m", message, "--", *safe_paths],
            check=True,
            capture_output=True,
            text=True,
        )
        rev = subprocess.run(
            ["git", "-C", str(self.root_path), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
        return rev.stdout.strip()
