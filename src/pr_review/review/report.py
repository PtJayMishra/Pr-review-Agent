"""Builds the consolidated report. The quality score is computed, not asked of a model, so equal
findings always give an equal assessment."""

from __future__ import annotations

from datetime import UTC, datetime

from pr_review.domain.models import (
    AgentResult,
    AgentSummary,
    Coverage,
    Finding,
    PRMetadata,
    QualityAssessment,
    RejectedFinding,
    ReviewReport,
    Severity,
)

_PENALTY = {Severity.CRITICAL: 40, Severity.HIGH: 20, Severity.MEDIUM: 7, Severity.LOW: 2}


def build_report(
    *,
    review_id: str,
    pr: PRMetadata,
    findings: list[Finding],
    rejected: list[RejectedFinding],
    duplicates_removed: int,
    coverage: Coverage,
    results: list[AgentResult],
) -> ReviewReport:
    counts = {s.value: sum(f.severity is s for f in findings) for s in Severity}
    return ReviewReport(
        review_id=review_id,
        pr=pr.ref,
        pr_title=pr.title,
        head_sha=pr.head_sha,
        generated_at=datetime.now(UTC),
        total=len(findings),
        severity_counts=counts,
        findings=findings,
        rejected=rejected,
        duplicates_removed=duplicates_removed,
        coverage=coverage,
        agents=[
            AgentSummary(
                agent=result.agent,
                findings=sum(f.agent is result.agent for f in findings),
                batches_completed=len(result.completed_batches),
                batches_failed=len(result.failures),
                llm_calls=result.llm_calls,
                llm_latency_seconds=round(result.llm_latency_seconds, 2),
                usage=result.usage,
                models=result.models,
            )
            for result in results
        ],
        quality=assess(findings, coverage),
    )


def assess(findings: list[Finding], coverage: Coverage) -> QualityAssessment:
    score = max(0, 100 - sum(_PENALTY[f.severity] for f in findings))
    worst = min((f.severity for f in findings), key=lambda s: s.rank, default=None)
    if worst is Severity.CRITICAL:
        verdict, summary = "Critical issues", "Fix the critical findings before merging."
    elif worst is Severity.HIGH:
        verdict, summary = "Needs changes", "Fix the high-severity findings before merging."
    elif worst is Severity.MEDIUM:
        verdict, summary = "Minor changes", "No serious defects found; consider the suggestions."
    elif worst is Severity.LOW:
        verdict, summary = "Good", "Only minor suggestions."
    elif coverage.files_reviewed == 0:
        verdict, summary = "Nothing to review", "The PR has no reviewable text changes."
    else:
        verdict, summary = "Good", "No issues found."
    if not coverage.complete:
        verdict += " (incomplete review)"
        summary += " Part of the analysis failed, so issues may have been missed."
    return QualityAssessment(score=score, verdict=verdict, summary=summary)
