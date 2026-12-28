"""Application service: starts, resumes and decides reviews, and owns their lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from pr_review.accounts.crypto import VaultCipher
from pr_review.accounts.github_auth import PerUserAuth, acting_as
from pr_review.accounts.service import AccountService
from pr_review.agents.prompts import PROMPT_VERSION
from pr_review.config import Settings
from pr_review.domain.errors import ReviewConflictError, ReviewNotFoundError, TransientError
from pr_review.domain.models import (
    AgentResult,
    ApprovalDecision,
    PRMetadata,
    ReviewRecord,
    ReviewStatus,
)
from pr_review.github.auth import GitHubAuth, build_auth
from pr_review.github.client import GitHubClient
from pr_review.github.urls import parse_pull_request_url
from pr_review.graph.builder import build_graph, checkpoint_serializer
from pr_review.graph.state import ReviewState
from pr_review.llm.factory import build_llm
from pr_review.observability import Tracing
from pr_review.ports import GitHubGateway, LLMProvider, ReviewRepository
from pr_review.storage import SqliteReviewRepository

logger = logging.getLogger(__name__)

_FINISHED = {
    ReviewStatus.PUBLISHED,
    ReviewStatus.REJECTED,
    ReviewStatus.STALE,
    ReviewStatus.FAILED,
}


class ReviewService:
    def __init__(
        self,
        settings: Settings,
        github: GitHubGateway,
        llm: LLMProvider,
        repository: ReviewRepository,
        checkpointer: BaseCheckpointSaver[Any],
        accounts: AccountService | None = None,
    ) -> None:
        self.accounts = accounts
        self._settings = settings
        self._github = github
        self._repository = repository
        self._checkpointer = checkpointer
        self._tracing = Tracing(settings)
        self._graph = build_graph(settings, github, llm, checkpointer)
        self._slots = asyncio.Semaphore(settings.api_max_concurrent_reviews)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        # Workflow step to "running", "done" or "failed", while a review is being processed
        self._progress: dict[str, dict[str, str]] = {}

    # -- commands --------------------------------------------------------------------------

    async def start(
        self, pr_url: str, *, force: bool = False, owner_id: str | None = None
    ) -> ReviewRecord:
        """Start a review, or return the existing one for the same commit and configuration."""
        ref = parse_pull_request_url(pr_url, self._settings.github_web_host)
        with acting_as(owner_id):
            pr = await self._github.get_pull_request(ref)
        now = datetime.now(UTC)
        record = ReviewRecord(
            review_id=self._review_id(pr, owner_id, uuid.uuid4().hex if force else ""),
            pr_url=pr.html_url,
            pr=ref,
            pr_title=pr.title,
            head_sha=pr.head_sha,
            owner_id=owner_id,
            status=ReviewStatus.RUNNING,
            created_at=now,
            updated_at=now,
            trace_id=str(uuid.uuid4()),
        )
        if await self._repository.create(record):
            self._launch(record.review_id)
            return record

        existing = await self.get(record.review_id)
        if existing.status is ReviewStatus.INTERRUPTED:
            return await self.resume(record.review_id)
        if await self._repository.transition(
            record.review_id, {ReviewStatus.FAILED, ReviewStatus.STALE}, ReviewStatus.RUNNING
        ):
            # A finished but unsuccessful run starts again from the beginning.
            await self._checkpointer.adelete_thread(record.review_id)
            await self._repository.save(record)
            self._launch(record.review_id)
            return record
        return existing

    async def decide(self, review_id: str, decision: ApprovalDecision) -> ReviewRecord:
        record = await self.get(review_id)
        if record.status is not ReviewStatus.AWAITING_APPROVAL or record.report is None:
            raise ReviewConflictError(f"The review is {record.status.value}, not awaiting approval")
        known = {finding.id for finding in record.report.findings}
        if unknown := set(decision.finding_ids or []) - known:
            raise ReviewConflictError(f"Unknown finding ids: {', '.join(sorted(unknown))}")
        target = ReviewStatus.PUBLISHING if decision.approved else ReviewStatus.RUNNING
        if not await self._repository.transition(
            review_id, {ReviewStatus.AWAITING_APPROVAL}, target
        ):
            raise ReviewConflictError("Someone else has just decided on this review")
        record.status = target
        record.decision = decision
        await self._repository.save(record)
        self._launch(review_id)
        await asyncio.to_thread(self._tracing.record_decision, record)
        return record

    async def resume(self, review_id: str) -> ReviewRecord:
        """Continue an interrupted review from its last checkpoint."""
        record = await self.get(review_id)
        decided = record.decision is not None and record.decision.approved
        target = ReviewStatus.PUBLISHING if decided else ReviewStatus.RUNNING
        if not await self._repository.transition(review_id, {ReviewStatus.INTERRUPTED}, target):
            raise ReviewConflictError(f"The review is {record.status.value}, not interrupted")
        self._launch(review_id)
        return await self.get(review_id)

    async def recover(self) -> int:
        """Pick up reviews that were in progress when the process stopped."""
        records = await self._repository.list_by_status(
            {ReviewStatus.RUNNING, ReviewStatus.PUBLISHING}
        )
        for record in records:
            self._launch(record.review_id)
        if records:
            logger.info("recovering reviews", extra={"count": len(records)})
        return len(records)

    async def recover_one(self, review_id: str) -> None:
        """Continue this review if an earlier process left it running."""
        record = await self.get(review_id)
        active = record.status in {ReviewStatus.RUNNING, ReviewStatus.PUBLISHING}
        if active and review_id not in self._tasks:
            self._launch(review_id)

    # -- queries ---------------------------------------------------------------------------

    async def get(self, review_id: str) -> ReviewRecord:
        record = await self._repository.get(review_id)
        if record is None:
            raise ReviewNotFoundError(f"No review with id {review_id}")
        return record

    async def list_recent(self, owner_id: str | None, limit: int = 30) -> list[ReviewRecord]:
        return await self._repository.list_recent(owner_id, limit)

    def progress(self, review_id: str) -> dict[str, str]:
        return dict(self._progress.get(review_id, {}))

    async def wait(self, review_id: str) -> ReviewRecord:
        """Wait until the review finishes or needs a decision."""
        if task := self._tasks.get(review_id):
            await asyncio.wait([task])
        return await self.get(review_id)

    # -- execution -------------------------------------------------------------------------

    def _review_id(self, pr: PRMetadata, owner_id: str | None, nonce: str) -> str:
        key = f"{pr.ref}@{pr.head_sha}|{self._settings.llm_model}|{PROMPT_VERSION}|{nonce}"
        if owner_id:
            key += f"|{owner_id}"  # users have separate reviews, even of the same PR
        return hashlib.sha256(key.lower().encode()).hexdigest()[:24]

    def _launch(self, review_id: str) -> None:
        task = asyncio.create_task(self._run(review_id), name=f"review-{review_id}")
        self._tasks[review_id] = task

        def finished(done: asyncio.Task[None]) -> None:
            if self._tasks.get(review_id) is done:
                del self._tasks[review_id]
            if not done.cancelled() and (error := done.exception()):
                logger.error("review task crashed", exc_info=error)

        task.add_done_callback(finished)

    async def _run(self, review_id: str) -> None:
        async with self._slots:
            record = await self.get(review_id)
            started = time.perf_counter()
            with self._tracing.activate(review_id), acting_as(record.owner_id):
                logger.info("review running", extra={"pr": str(record.pr)})
                try:
                    await self._advance(record)
                except TransientError as exc:
                    record.status, record.error = ReviewStatus.INTERRUPTED, str(exc)
                    logger.warning("review interrupted", extra={"error": str(exc)})
                except Exception as exc:
                    # Unexpected, so keep the checkpoint: it can be resumed after a fix.
                    record.status = ReviewStatus.INTERRUPTED
                    record.error = f"unexpected {type(exc).__name__}"
                    logger.exception("review crashed")
                record.duration_seconds += round(time.perf_counter() - started, 3)
                await self._repository.save(record)
                self._progress.pop(review_id, None)
                logger.info("review paused or finished", extra={"status": record.status.value})
            if record.status in _FINISHED:
                # Checkpoints contain source code; do not keep them longer than needed.
                await self._checkpointer.adelete_thread(review_id)

    async def _advance(self, record: ReviewRecord) -> None:
        """Run the graph until it ends or waits for approval, then copy the outcome over."""
        config: RunnableConfig = {
            "configurable": {"thread_id": record.review_id},
            "run_name": "pr_review",
            "tags": ["pr-review"],
            "metadata": {
                "review_id": record.review_id,
                "pr": str(record.pr),
                "head_sha": record.head_sha,
                "llm_model": self._settings.llm_model,
                "prompt_version": PROMPT_VERSION,
            },
        }
        snapshot = await self._graph.aget_state(config)
        graph_input: ReviewState | Command[Any] | None
        if not snapshot.values:
            graph_input = ReviewState(
                review_id=record.review_id, ref=record.pr, expected_head_sha=record.head_sha
            )
            # The first segment carries the id that human feedback is attached to.
            config["run_id"] = uuid.UUID(record.trace_id)
        elif snapshot.interrupts and record.decision is not None:
            graph_input = Command(resume=record.decision.model_dump(mode="json"))
        else:
            graph_input = None  # continue after the last completed step
        steps = self._progress[record.review_id] = {}
        async for event in self._graph.astream(graph_input, config, stream_mode="tasks"):
            _track(steps, event)

        snapshot = await self._graph.aget_state(config)
        values = snapshot.values
        record.report = values.get("report")
        record.decision = values.get("decision", record.decision)
        record.publish_result = values.get("publish_result")
        record.timings = values.get("timings", [])
        record.error = values.get("error")
        record.status = ReviewStatus.AWAITING_APPROVAL if snapshot.interrupts else values["status"]

    async def aclose(self) -> None:
        """Stop running reviews. Their status stays "running", so recover() continues them."""
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.to_thread(self._tracing.flush)


def _track(steps: dict[str, str], event: Any) -> None:
    name = event["name"]
    if "result" not in event and "error" not in event:
        steps[name] = "running"
        return
    result = event.get("result") or {}
    values = result.values() if isinstance(result, dict) else ()
    failed = any(isinstance(v, AgentResult) and v.failures for v in values)
    steps[name] = "failed" if failed or event.get("error") else "done"


@asynccontextmanager
async def create_service(
    settings: Settings,
    *,
    github: GitHubGateway | None = None,
    llm: LLMProvider | None = None,
) -> AsyncIterator[ReviewService]:
    """Composition root: the only place that knows the concrete adapters."""
    await asyncio.to_thread(settings.data_dir.mkdir, parents=True, exist_ok=True)
    async with AsyncExitStack() as stack:
        accounts: AccountService | None = None
        if settings.vault_key:
            accounts_db = await stack.enter_async_context(
                aiosqlite.connect(settings.data_dir / "accounts.db")
            )
            accounts = AccountService(
                accounts_db,
                VaultCipher(settings.vault_key.get_secret_value()),
                allow_signup=settings.accounts_allow_signup,
            )
            await accounts.setup()
        if github is None:
            auth: GitHubAuth
            if accounts:
                has_own = settings.github_app_id or settings.github_token
                auth = PerUserAuth(accounts, build_auth(settings) if has_own else None)
            else:
                auth = build_auth(settings)
            github = GitHubClient(settings, auth)
            stack.push_async_callback(github.aclose)
        if llm is None:
            llm = build_llm(settings)
            stack.push_async_callback(llm.aclose)
        reviews_db = await stack.enter_async_context(
            aiosqlite.connect(settings.data_dir / "reviews.db")
        )
        checkpoints_db = await stack.enter_async_context(
            aiosqlite.connect(settings.data_dir / "checkpoints.db")
        )
        repository = SqliteReviewRepository(reviews_db)
        await repository.setup()
        checkpointer = AsyncSqliteSaver(checkpoints_db, serde=checkpoint_serializer())
        await checkpointer.setup()
        service = ReviewService(settings, github, llm, repository, checkpointer, accounts)
        stack.push_async_callback(service.aclose)
        yield service
