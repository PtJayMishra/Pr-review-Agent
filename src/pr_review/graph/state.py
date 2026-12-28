"""Shared workflow state.

Each agent writes only its own result key, so the parallel branches cannot conflict and need no
reducer. The state is checkpointed after every step: never put credentials in it.
"""

from __future__ import annotations

import operator
from typing import Annotated, Required, TypedDict

from pr_review.domain.models import (
    AgentName,
    AgentResult,
    ApprovalDecision,
    ChangedFile,
    CodeBatch,
    Finding,
    NodeTiming,
    PRMetadata,
    PublishResult,
    PullRequestRef,
    RejectedFinding,
    ReviewReport,
    ReviewStatus,
    SkippedFile,
)


class ReviewState(TypedDict, total=False):
    # Input
    review_id: Required[str]
    ref: Required[PullRequestRef]
    expected_head_sha: Required[str]

    # PR context (repository information is in pr.repository, diffs are in files[].patch)
    pr: PRMetadata
    files: list[ChangedFile]
    files_changed: int
    guidelines: str | None
    batches: list[CodeBatch]
    skipped: list[SkippedFile]

    # Agent results
    bug_result: AgentResult
    security_result: AgentResult
    style_result: AgentResult
    attempt: int

    # Aggregation
    findings: list[Finding]
    rejected: list[RejectedFinding]
    duplicates_removed: int
    report: ReviewReport

    # Outcome
    decision: ApprovalDecision
    publish_result: PublishResult
    status: ReviewStatus
    error: str

    # Execution metadata
    timings: Annotated[list[NodeTiming], operator.add]


def agent_result(state: ReviewState, agent: AgentName) -> AgentResult | None:
    match agent:
        case AgentName.BUG:
            return state.get("bug_result")
        case AgentName.SECURITY:
            return state.get("security_result")
        case AgentName.STYLE:
            return state.get("style_result")
