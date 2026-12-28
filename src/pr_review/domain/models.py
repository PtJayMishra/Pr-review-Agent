"""Domain models. This module depends on nothing but Pydantic."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AgentName(StrEnum):
    BUG = "bug"
    SECURITY = "security"
    STYLE = "style"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        """0 is the most severe."""
        return list(Severity).index(self)


class ReviewStatus(StrEnum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    REJECTED = "rejected"
    STALE = "stale"
    INTERRUPTED = "interrupted"  # transient failure; resumable from the checkpoint
    FAILED = "failed"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PullRequestRef(Model):
    owner: str
    repo: str
    number: int

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"

    def __str__(self) -> str:
        return f"{self.full_name}#{self.number}"


class RepositoryInfo(Model):
    full_name: str
    private: bool
    default_branch: str
    language: str | None = None


class PRMetadata(Model):
    ref: PullRequestRef
    title: str
    body: str
    author: str
    state: str
    draft: bool
    base_ref: str
    base_sha: str
    head_ref: str
    head_sha: str
    changed_files: int
    additions: int
    deletions: int
    html_url: str
    repository: RepositoryInfo


class ChangedFile(Model):
    path: str
    status: str
    additions: int
    deletions: int
    patch: str | None = None
    previous_path: str | None = None
    # Head revision, used as surrounding context. None if it could not be fetched.
    content: str | None = None


class SkippedFile(Model):
    path: str
    reason: str


class CodeBatch(Model):
    """One LLM request's worth of rendered diff."""

    id: str
    paths: list[str]
    segments: list[str]

    @property
    def text(self) -> str:
        return "\n\n".join(self.segments)


class Finding(Model):
    id: str = ""  # stable fingerprint, assigned after aggregation
    agent: AgentName
    category: str
    title: str
    description: str
    explanation: str
    path: str
    start_line: int
    end_line: int
    severity: Severity
    confidence: float
    evidence: str
    recommendation: str
    impact: str | None = None
    cwe: str | None = None
    suggested_code: str | None = None
    # True if suggested_code can replace start_line..end_line verbatim
    replaces_lines: bool = False
    also_reported_by: list[AgentName] = Field(default_factory=list)


class RejectedFinding(Model):
    agent: AgentName
    path: str
    line: int
    title: str
    reason: str


class TokenUsage(Model):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
        )


class BatchFailure(Model):
    batch_id: str
    error_type: str
    message: str
    retryable: bool


class AgentResult(Model):
    agent: AgentName
    findings: list[Finding] = Field(default_factory=list)
    completed_batches: list[str] = Field(default_factory=list)
    failures: list[BatchFailure] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    llm_calls: int = 0
    llm_latency_seconds: float = 0.0
    models: list[str] = Field(default_factory=list)

    @property
    def has_retryable_failures(self) -> bool:
        return any(f.retryable for f in self.failures)


class NodeTiming(Model):
    node: str
    seconds: float


class AgentSummary(Model):
    agent: AgentName
    findings: int
    batches_completed: int
    batches_failed: int
    llm_calls: int
    llm_latency_seconds: float
    usage: TokenUsage
    models: list[str]


class Coverage(Model):
    files_changed: int
    files_reviewed: int
    skipped: list[SkippedFile]
    failures: list[str]

    @property
    def complete(self) -> bool:
        """Deliberate exclusions (lock files, binaries) still count as skipped files, but
        only a failed analysis makes a review incomplete."""
        return not self.failures


class QualityAssessment(Model):
    score: int
    verdict: str
    summary: str


class ReviewReport(Model):
    review_id: str
    pr: PullRequestRef
    pr_title: str
    head_sha: str
    generated_at: datetime
    total: int
    severity_counts: dict[str, int]
    findings: list[Finding]
    rejected: list[RejectedFinding]
    duplicates_removed: int
    coverage: Coverage
    agents: list[AgentSummary]
    quality: QualityAssessment


class ApprovalDecision(Model):
    approved: bool
    reviewer: str = Field(min_length=1, max_length=200)
    # None means every finding in the report
    finding_ids: list[str] | None = None
    note: str | None = Field(default=None, max_length=2000)


class PublishResult(Model):
    status: str  # published | already_published
    review_url: str | None = None
    inline_comments: int = 0
    summary_only_findings: int = 0
    skipped_existing: int = 0


class ReviewRecord(Model):
    review_id: str
    pr_url: str
    pr: PullRequestRef
    pr_title: str = ""
    head_sha: str
    owner_id: str | None = None  # None: started through the API token or the command line
    status: ReviewStatus
    created_at: datetime
    updated_at: datetime
    trace_id: str
    report: ReviewReport | None = None
    decision: ApprovalDecision | None = None
    publish_result: PublishResult | None = None
    error: str | None = None
    duration_seconds: float = 0.0  # execution time, excluding the wait for approval
    timings: list[NodeTiming] = Field(default_factory=list)
