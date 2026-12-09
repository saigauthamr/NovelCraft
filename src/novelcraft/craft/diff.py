"""Paragraph-level delivered-vs-edited diff classifier for edit-learning."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field


@dataclass
class EditHunk:
    kind: str  # "cut" | "added" | "tightened" | "expanded" | "rewritten"
    before: str
    after: str
    word_delta: int


@dataclass
class EditDiffSummary:
    changed: bool
    similarity_ratio: float
    total_word_delta: int
    counts_by_kind: dict[str, int] = field(default_factory=dict)
    hunks: list[EditHunk] = field(default_factory=list)


def _split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in text.strip().split("\n\n") if p.strip()]


def diff_delivered_vs_edited(delivered: str, edited: str) -> EditDiffSummary:
    old_paras = _split_paragraphs(delivered)
    new_paras = _split_paragraphs(edited)
    matcher = difflib.SequenceMatcher(None, old_paras, new_paras)
    ratio = round(matcher.ratio(), 4)

    hunks: list[EditHunk] = []
    counts: dict[str, int] = {"cut": 0, "added": 0, "tightened": 0, "expanded": 0, "rewritten": 0}
    total_delta = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        before = "\n\n".join(old_paras[i1:i2])
        after = "\n\n".join(new_paras[j1:j2])
        w_before = len(before.split())
        w_after = len(after.split())
        delta = w_after - w_before
        total_delta += delta

        if tag == "delete":
            kind = "cut"
        elif tag == "insert":
            kind = "added"
        else:
            if w_after < w_before * 0.8:
                kind = "tightened"
            elif w_after > w_before * 1.2:
                kind = "expanded"
            else:
                kind = "rewritten"
        counts[kind] += 1
        hunks.append(EditHunk(kind=kind, before=before, after=after, word_delta=delta))

    return EditDiffSummary(
        changed=bool(hunks),
        similarity_ratio=ratio,
        total_word_delta=total_delta,
        counts_by_kind=counts,
        hunks=hunks,
    )
