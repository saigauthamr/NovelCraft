"""Zero-LLM deterministic prose habit counter with line numbers.

Detects machine-writing habits a drafter cannot hear in its own prose:
comparisons/similes, negative ("did not") narration, body-part emotion reports,
hedges/qualifiers, and filter verbs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from novelcraft.domain.models import Finding

PATTERNS: dict[str, tuple[re.Pattern[str], str, float]] = {
    "comparisons": (
        re.compile(r"\b(?:like a|as if|as though|reminded (?:him|her|them) of)\b", re.I),
        "Overused simile or comparison marker",
        8.0,  # threshold per 1000 words
    ),
    "negative_narration": (
        re.compile(r"\b(?:did not|didn't|wasn't|were not|never quite|not quite)\b", re.I),
        "Negative ('did not' / 'wasn't') narration",
        10.0,
    ),
    "body_reports": (
        re.compile(
            r"\b(?:chest tightened|stomach dropped|heart hammered|heart pounded|jaw clenched|knuckles whitened|breath hitched|lump in (?:his|her|their) throat|cold sweat|pulse raced)\b",
            re.I,
        ),
        "Stock body-part emotion report",
        3.0,
    ),
    "hedges": (
        re.compile(r"\b(?:almost|seemingly|slightly|somewhat|barely|just a little|kind of|sort of|a bit)\b", re.I),
        "Hedge or qualifier softening the sentence",
        12.0,
    ),
    "filter_verbs": (
        re.compile(r"\b(?:he|she|they|i)\s+(?:felt|saw|heard|noticed|realized|watched|sensed|wondered)\b", re.I),
        "Filter verb distancing POV",
        8.0,
    ),
    "ai_cliches": (
        re.compile(
            r"\b(?:a testament to|unspoken understanding|hung heavy in the air|electricity crackled|piercing gaze|let out a breath (?:he|she|they) didn't know)\b",
            re.I,
        ),
        "Recognizable AI prose cliche",
        0.5,
    ),
}


@dataclass
class HabitHit:
    category: str
    line_number: int
    match: str
    line_excerpt: str


@dataclass
class HabitReport:
    word_count: int
    counts: dict[str, int] = field(default_factory=dict)
    per_1k_words: dict[str, float] = field(default_factory=dict)
    hits: list[HabitHit] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def total_hits(self) -> int:
        return sum(self.counts.values())

    @property
    def density_per_1k(self) -> float:
        if self.word_count <= 0:
            return 0.0
        return round((self.total_hits / self.word_count) * 1000.0, 2)


def analyze_prose_habits(prose: str) -> HabitReport:
    words = re.findall(r"\b[\w'-]+\b", prose)
    word_count = len(words)
    report = HabitReport(word_count=word_count)

    for cat in PATTERNS:
        report.counts[cat] = 0

    for line_no, line in enumerate(prose.splitlines(), start=1):
        if line.strip().startswith("<!--") or line.strip().startswith("#"):
            continue
        for cat, (pattern, _desc, _thresh) in PATTERNS.items():
            for match in pattern.finditer(line):
                report.counts[cat] += 1
                report.hits.append(
                    HabitHit(
                        category=cat,
                        line_number=line_no,
                        match=match.group(0),
                        line_excerpt=line.strip()[:140],
                    )
                )

    denom = max(word_count, 100) / 1000.0
    for cat, (_pattern, desc, threshold) in PATTERNS.items():
        rate = round(report.counts[cat] / denom, 2)
        report.per_1k_words[cat] = rate
        if report.counts[cat] > 0 and rate >= threshold:
            sample_lines = [str(h.line_number) for h in report.hits if h.category == cat][:6]
            report.findings.append(
                Finding(
                    check_id="prose.tells.01",
                    category="habits",
                    severity="major" if cat in ("ai_cliches", "body_reports") else "minor",
                    line_number=int(sample_lines[0]) if sample_lines else None,
                    message=f"{desc}: {report.counts[cat]} occurrences ({rate}/1k words) at lines {', '.join(sample_lines)}.",
                    suggestion="Rewrite flagged lines directly from inside POV action and concrete observation.",
                )
            )
    return report
