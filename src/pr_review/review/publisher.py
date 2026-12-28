"""Publishes approved findings as a single COMMENT review, at most once."""

from __future__ import annotations

import asyncio
import logging

from pr_review.domain.errors import (
    GitHubTransientError,
    GitHubValidationError,
    StalePullRequestError,
)
from pr_review.domain.models import ApprovalDecision, PublishResult, ReviewReport
from pr_review.ports import GitHubGateway
from pr_review.review.markdown import inline_comment, summary_body

logger = logging.getLogger(__name__)


class ReviewPublisher:
    def __init__(
        self,
        github: GitHubGateway,
        *,
        max_inline: int,
        attempts: int = 3,
        backoff_seconds: float = 3,
    ) -> None:
        self._github = github
        self._max_inline = max_inline
        self._attempts = attempts
        self._backoff = backoff_seconds

    async def publish(self, report: ReviewReport, decision: ApprovalDecision) -> PublishResult:
        for attempt in range(1, self._attempts + 1):
            try:
                # Each attempt looks for our marker first, so a POST that timed out after GitHub
                # had accepted it is recognised instead of repeated.
                return await self._publish_once(report, decision)
            except GitHubTransientError as exc:
                if attempt == self._attempts:
                    raise
                logger.warning("publish retry", extra={"attempt": attempt, "error": str(exc)})
                await asyncio.sleep(self._backoff * attempt)
        raise AssertionError("unreachable")

    async def _publish_once(
        self, report: ReviewReport, decision: ApprovalDecision
    ) -> PublishResult:
        existing = await self._github.existing_feedback(report.pr)
        if url := existing.review_urls.get(report.review_id):
            return PublishResult(status="already_published", review_url=url)

        pr = await self._github.get_pull_request(report.pr)
        if pr.state != "open":
            raise StalePullRequestError(f"The pull request is {pr.state}")
        if pr.head_sha != report.head_sha:
            raise StalePullRequestError(
                f"New commits were pushed (reviewed {report.head_sha[:7]}, now {pr.head_sha[:7]})"
            )

        chosen = None if decision.finding_ids is None else set(decision.finding_ids)
        selected = [f for f in report.findings if chosen is None or f.id in chosen]
        fresh = [f for f in selected if f.id not in existing.finding_ids]
        inline, rest = fresh[: self._max_inline], fresh[self._max_inline :]
        skipped = len(selected) - len(fresh)
        try:
            url = await self._github.create_review(
                report.pr,
                commit_sha=report.head_sha,
                body=summary_body(report, selected, rest, skipped),
                comments=[inline_comment(f) for f in inline],
            )
        except GitHubValidationError as exc:
            if not inline:
                raise
            # GitHub rejects the whole review if it dislikes one anchor. Post everything in the
            # summary rather than lose the review.
            logger.warning("inline comments rejected, using summary", extra={"error": str(exc)})
            inline, rest = [], fresh
            url = await self._github.create_review(
                report.pr,
                commit_sha=report.head_sha,
                body=summary_body(report, selected, rest, skipped),
                comments=[],
            )
        return PublishResult(
            status="published",
            review_url=url,
            inline_comments=len(inline),
            summary_only_findings=len(rest),
            skipped_existing=skipped,
        )
