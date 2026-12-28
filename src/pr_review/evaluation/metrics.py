"""Scoring. Pure functions, so the metrics themselves can be unit-tested."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

from pr_review.domain.models import AgentName, Finding
from pr_review.evaluation.dataset import Case, Expected

_LINE_TOLERANCE = 2


@dataclass(slots=True)
class CaseScore:
    matches: list[tuple[Expected, Finding]] = field(default_factory=list)
    missed: list[Expected] = field(default_factory=list)
    false_positives: list[Finding] = field(default_factory=list)


def score_case(case: Case, findings: list[Finding]) -> CaseScore:
    """Compare findings with the labels.

    Bug and security findings that match no label are false positives. Style findings are not
    counted as such, because several reasonable style remarks can exist beyond the labelled ones.
    """
    score = CaseScore()
    explained: set[int] = set()
    for expected in case.expected:
        line = case.line_of(expected)
        hits = [i for i, f in enumerate(findings) if _matches(f, expected, line)]
        explained.update(hits)
        if hits:
            score.matches.append((expected, findings[hits[0]]))
        else:
            score.missed.append(expected)
    score.false_positives = [
        f for i, f in enumerate(findings) if i not in explained and f.agent is not AgentName.STYLE
    ]
    return score


def _matches(finding: Finding, expected: Expected, line: int) -> bool:
    return (
        finding.path == expected.path
        and finding.start_line - _LINE_TOLERANCE <= line <= finding.end_line + _LINE_TOLERANCE
        and (finding.agent is expected.agent or expected.agent in finding.also_reported_by)
        and finding.category in expected.categories
    )


def recall(scores: list[CaseScore], agent: AgentName) -> float | None:
    found = sum(e.agent is agent for s in scores for e, _ in s.matches)
    missed = sum(e.agent is agent for s in scores for e in s.missed)
    return found / (found + missed) if found + missed else None


def false_positive_rate(scores: list[CaseScore]) -> float | None:
    """Share of the reported bug and security findings that are wrong."""
    wrong = sum(len(s.false_positives) for s in scores)
    right = sum(e.agent is not AgentName.STYLE for s in scores for e, _ in s.matches)
    return wrong / (wrong + right) if wrong + right else None


def consistency(runs: list[list[Finding]]) -> float | None:
    """Mean pairwise overlap (Jaccard) of the issues found by repeated runs of one case."""
    if len(runs) < 2:
        return None
    keys = [{(f.path, f.agent, f.category, f.start_line) for f in run} for run in runs]
    pairs = [len(a & b) / len(a | b) if a | b else 1.0 for a, b in combinations(keys, 2)]
    return sum(pairs) / len(pairs)


def mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None
