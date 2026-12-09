"""Deterministic surface text, vocabulary, and status-marker checker."""

from __future__ import annotations

import re

from novelcraft.domain.models import Finding

STATUS_MARKER_RE = re.compile(r"<!--\s*status:[^>]+-->", re.I)
PENDING_TAG_RE = re.compile(r"\[(pending major|pending minor|TODO|TBD|FIXME)\]", re.I)


def run_text_checks(
    prose: str,
    *,
    avoided_terms: list[str] | None = None,
    min_words: int = 0,
    max_words: int = 0,
) -> list[Finding]:
    """Check prose against avoided vocabulary, leftover markers, and optional word bounds."""
    findings: list[Finding] = []
    avoided = [t.strip() for t in (avoided_terms or []) if t.strip()]

    for line_no, line in enumerate(prose.splitlines(), start=1):
        if PENDING_TAG_RE.search(line):
            findings.append(
                Finding(
                    category="prose",
                    severity="major",
                    line_number=line_no,
                    excerpt=line.strip()[:120],
                    message="Leftover placeholder or pending marker found in scene prose.",
                    suggestion="Resolve or remove the marker before accepting.",
                )
            )
        for term in avoided:
            if re.search(rf"\b{re.escape(term)}\b", line, re.I):
                findings.append(
                    Finding(
                        category="vocab",
                        severity="minor",
                        line_number=line_no,
                        excerpt=line.strip()[:120],
                        message=f"Avoided vocabulary term '{term}' appears in prose.",
                        suggestion=f"Replace '{term}' with a preferred term from kb/vocab.md.",
                    )
                )

    clean_text = STATUS_MARKER_RE.sub("", prose)
    word_count = len(re.findall(r"\b[\w'-]+\b", clean_text))
    if min_words > 0 and word_count < min_words:
        findings.append(
            Finding(
                category="prose",
                severity="minor",
                message=f"Scene word count ({word_count}) is below target minimum ({min_words}).",
            )
        )
    if max_words > 0 and word_count > max_words:
        findings.append(
            Finding(
                category="prose",
                severity="minor",
                message=f"Scene word count ({word_count}) exceeds target maximum ({max_words}).",
            )
        )
    return findings
