"""Merges duplicates, assigns stable ids and orders findings by severity."""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from pr_review.domain.models import AgentName, Finding

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by for from in is it of on or the to via with".split()
)
_LINE_SLACK = 2


def aggregate(findings: list[Finding]) -> tuple[list[Finding], int]:
    """Return (unique findings, most severe first; number of duplicates merged)."""
    unique: list[Finding] = []
    for finding in sorted(findings, key=_priority):
        for index, kept in enumerate(unique):
            if is_duplicate(kept, finding):
                unique[index] = _merge(kept, finding)
                break
        else:
            unique.append(finding)
    return _assign_ids(unique), len(findings) - len(unique)


def _priority(finding: Finding) -> tuple[int, int, float, str, int]:
    agents = [AgentName.SECURITY, AgentName.BUG, AgentName.STYLE]
    return (
        finding.severity.rank,
        agents.index(finding.agent),
        -finding.confidence,
        finding.path,
        finding.start_line,
    )


def is_duplicate(a: Finding, b: Finding) -> bool:
    if a.path != b.path:
        return False
    if a.start_line > b.end_line + _LINE_SLACK or b.start_line > a.end_line + _LINE_SLACK:
        return False
    overlap = a.start_line <= b.end_line and b.start_line <= a.end_line
    if overlap and a.agent == b.agent and a.category == b.category:
        return similarity(a, b) >= 0.2
    return similarity(a, b) >= (0.4 if overlap else 0.6)


def similarity(a: Finding, b: Finding) -> float:
    """Word overlap of the titles (Jaccard index)."""
    left, right = _words(a.title), _words(b.title)
    return len(left & right) / len(left | right) if left and right else 0.0


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _STOPWORDS


def _merge(kept: Finding, duplicate: Finding) -> Finding:
    reporters = {duplicate.agent, *duplicate.also_reported_by, *kept.also_reported_by}
    return kept.model_copy(
        update={
            "also_reported_by": sorted(reporters - {kept.agent}),
            "confidence": max(kept.confidence, duplicate.confidence),
            "impact": kept.impact or duplicate.impact,
            "cwe": kept.cwe or duplicate.cwe,
        }
    )


def _assign_ids(findings: list[Finding]) -> list[Finding]:
    """Fingerprint the code rather than the line number or the model's wording, so that the same
    issue keeps its id when a later push moves it or the model phrases it differently."""
    seen: Counter[str] = Counter()
    ids: dict[int, str] = {}
    for index in sorted(range(len(findings)), key=lambda i: findings[i].start_line):
        finding = findings[index]
        code = " ".join(finding.evidence.split())
        key = f"{finding.path}\0{finding.agent}\0{finding.category}\0{code}"
        digest = hashlib.sha256(f"{key}\0{seen[key]}".encode()).hexdigest()
        seen[key] += 1  # the same bad line can occur twice in a file
        ids[index] = digest[:16]
    return [f.model_copy(update={"id": ids[i]}) for i, f in enumerate(findings)]
