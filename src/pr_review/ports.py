"""Interfaces between the application core and the outside world."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel

from pr_review.domain.models import (
    ChangedFile,
    PRMetadata,
    PullRequestRef,
    ReviewRecord,
    ReviewStatus,
    TokenUsage,
)


@dataclass(frozen=True, slots=True)
class LLMResponse[T: BaseModel]:
    output: T
    usage: TokenUsage
    model: str
    latency_seconds: float


class LLMProvider(Protocol):
    async def generate[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], name: str
    ) -> LLMResponse[T]:
        """Return output validated against schema, or raise an LLM* domain error."""
        ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class ExistingFeedback:
    """What this app has already posted on a PR."""

    review_urls: dict[str, str]  # review id to URL
    finding_ids: frozenset[str]


class GitHubGateway(Protocol):
    async def get_pull_request(self, ref: PullRequestRef) -> PRMetadata: ...

    async def list_changed_files(self, ref: PullRequestRef) -> list[ChangedFile]: ...

    async def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None: ...

    async def existing_feedback(self, ref: PullRequestRef) -> ExistingFeedback: ...

    async def create_review(
        self, ref: PullRequestRef, *, commit_sha: str, body: str, comments: list[dict[str, Any]]
    ) -> str:
        """Post one COMMENT review and return its URL."""
        ...

    async def aclose(self) -> None: ...


class ReviewRepository(Protocol):
    async def create(self, record: ReviewRecord) -> bool:
        """Insert the record. Return False if the id already exists."""
        ...

    async def get(self, review_id: str) -> ReviewRecord | None: ...

    async def save(self, record: ReviewRecord) -> None: ...

    async def transition(
        self, review_id: str, expected: set[ReviewStatus], new: ReviewStatus
    ) -> bool:
        """Compare-and-set on status, so that only one caller wins."""
        ...

    async def list_recent(self, owner_id: str | None, limit: int) -> list[ReviewRecord]: ...

    async def list_by_status(self, statuses: set[ReviewStatus]) -> list[ReviewRecord]: ...
