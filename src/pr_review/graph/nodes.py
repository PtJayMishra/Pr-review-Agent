"""Workflow nodes. They translate between the state and the application modules."""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.types import interrupt

from pr_review.agents.batching import build_batches, select_files
from pr_review.agents.runner import ReviewAgent
from pr_review.agents.specs import AGENT_SPECS
from pr_review.config import Settings
from pr_review.domain.errors import PermanentError, StalePullRequestError
from pr_review.domain.models import (
    AgentName,
    AgentResult,
    ApprovalDecision,
    ChangedFile,
    Coverage,
    NodeTiming,
    ReviewStatus,
    SkippedFile,
)
from pr_review.graph.state import ReviewState, agent_result
from pr_review.ports import GitHubGateway, LLMProvider
from pr_review.review.aggregation import aggregate
from pr_review.review.publisher import ReviewPublisher
from pr_review.review.report import build_report
from pr_review.review.validation import validate_findings

logger = logging.getLogger(__name__)
Update = dict[str, Any]

_MAX_GUIDELINE_CHARS = 20_000


def _instrumented(method: Callable[..., Awaitable[Update]]) -> Callable[..., Awaitable[Update]]:
    """Record timing, and turn permanent errors into state so that edges can route on them.

    Transient errors pass through: LangGraph retries the node, and if that fails too the run
    stops at a checkpoint from which it can be resumed.
    """

    @functools.wraps(method)
    async def wrapper(self: ReviewNodes, state: ReviewState) -> Update:
        started = time.perf_counter()
        node = method.__name__
        try:
            update = await method(self, state)
        except StalePullRequestError as exc:
            update = {"status": ReviewStatus.STALE, "error": str(exc)}
        except PermanentError as exc:
            logger.error("node failed", extra={"node": node, "error": str(exc)})
            update = {"status": ReviewStatus.FAILED, "error": f"{node}: {exc}"}
        seconds = round(time.perf_counter() - started, 3)
        logger.info("node finished", extra={"node": node, "seconds": seconds})
        return {**update, "timings": [NodeTiming(node=node, seconds=seconds)]}

    return wrapper


class ReviewNodes:
    def __init__(self, settings: Settings, github: GitHubGateway, llm: LLMProvider) -> None:
        self._settings = settings
        self._github = github
        self._agents = {name: ReviewAgent(spec, llm) for name, spec in AGENT_SPECS.items()}
        self._publisher = ReviewPublisher(github, max_inline=settings.review_max_inline_comments)

    @_instrumented
    async def fetch_pr(self, state: ReviewState) -> Update:
        # The files endpoint always describes the latest head. Reading the metadata afterwards
        # and comparing the head proves that the diff belongs to the commit we were asked for.
        files = await self._github.list_changed_files(state["ref"])
        pr = await self._github.get_pull_request(state["ref"])
        if pr.head_sha != state["expected_head_sha"]:
            raise StalePullRequestError("New commits were pushed while the PR was being fetched")
        return {"pr": pr, "files": files, "files_changed": pr.changed_files}

    @_instrumented
    async def prepare_context(self, state: ReviewState) -> Update:
        settings, pr = self._settings, state["pr"]
        files, skipped = select_files(state["files"], settings.review_ignore_globs)

        async def with_content(file: ChangedFile) -> ChangedFile:
            content = await self._github.get_file(pr.ref, file.path, pr.head_sha)
            return file.model_copy(update={"content": content})

        guidelines, loaded = await asyncio.gather(
            self._load_guidelines(state), asyncio.gather(*(with_content(f) for f in files))
        )
        batches, over_limit = build_batches(
            loaded,
            max_chars=settings.review_max_batch_chars,
            max_batches=settings.review_max_batches,
            context_lines=settings.review_context_lines,
        )
        if (missing := pr.changed_files - len(state["files"])) > 0:
            # GitHub lists at most 3,000 files per PR.
            over_limit.append(
                SkippedFile(
                    path=f"({missing} more files)",
                    reason="not listed by the GitHub API (too many files)",
                )
            )
        # Full file contents stay out of the state: the batches hold all that is needed.
        return {
            "files": files,
            "batches": batches,
            "skipped": skipped + over_limit,
            "guidelines": guidelines,
            "attempt": 1,
        }

    async def _load_guidelines(self, state: ReviewState) -> str | None:
        pr = state["pr"]
        for path in self._settings.review_guideline_paths:
            # Read from the base commit, so that a PR cannot rewrite the rules it is judged by.
            if text := await self._github.get_file(pr.ref, path, pr.base_sha):
                return text[:_MAX_GUIDELINE_CHARS]
        return None

    @_instrumented
    async def bug_agent(self, state: ReviewState) -> Update:
        return {"bug_result": await self._run_agent(AgentName.BUG, state)}

    @_instrumented
    async def security_agent(self, state: ReviewState) -> Update:
        return {"security_result": await self._run_agent(AgentName.SECURITY, state)}

    @_instrumented
    async def style_agent(self, state: ReviewState) -> Update:
        return {"style_result": await self._run_agent(AgentName.STYLE, state)}

    async def _run_agent(self, name: AgentName, state: ReviewState) -> AgentResult:
        return await self._agents[name].run(
            state["pr"], state.get("guidelines"), state["batches"], agent_result(state, name)
        )

    @_instrumented
    async def collect_results(self, state: ReviewState) -> Update:
        """Join point of the parallel branches. Fails the run only if nothing succeeded."""
        results = [r for name in AgentName if (r := agent_result(state, name))]
        retry_left = state["attempt"] < self._settings.review_max_agent_attempts
        if retry_left and any(r.has_retryable_failures for r in results):
            return {}
        if not any(r.completed_batches for r in results):
            reasons = sorted({f.message for r in results for f in r.failures})
            raise PermanentError("every agent failed: " + "; ".join(reasons)[:1000])
        return {}

    @_instrumented
    async def schedule_retry(self, state: ReviewState) -> Update:
        delay = self._settings.review_retry_backoff_seconds * 2 ** (state["attempt"] - 1)
        logger.warning(
            "retrying failed batches",
            extra={"attempt": state["attempt"] + 1, "wait_seconds": delay},
        )
        await asyncio.sleep(delay)
        return {"attempt": state["attempt"] + 1}

    @_instrumented
    async def validate_results(self, state: ReviewState) -> Update:
        results = [r for name in AgentName if (r := agent_result(state, name))]
        valid, rejected = validate_findings(
            [f for r in results for f in r.findings],
            state["files"],
            self._settings.review_min_confidence,
        )
        return {"findings": valid, "rejected": rejected}

    @_instrumented
    async def aggregate_findings(self, state: ReviewState) -> Update:
        findings, duplicates = aggregate(state["findings"])
        return {"findings": findings, "duplicates_removed": duplicates}

    @_instrumented
    async def generate_report(self, state: ReviewState) -> Update:
        results = [r for name in AgentName if (r := agent_result(state, name))]
        paths = {batch.id: batch.paths for batch in state["batches"]}
        failures = [
            f"{result.agent.value} agent could not review {', '.join(paths[f.batch_id])}: "
            f"{f.message}"
            for result in results
            for f in result.failures
        ]
        coverage = Coverage(
            files_changed=state["files_changed"],
            files_reviewed=len({path for batch in state["batches"] for path in batch.paths}),
            skipped=state["skipped"],
            failures=failures,
        )
        report = build_report(
            review_id=state["review_id"],
            pr=state["pr"],
            findings=state["findings"],
            rejected=state["rejected"],
            duplicates_removed=state["duplicates_removed"],
            coverage=coverage,
            results=results,
        )
        # The source code is no longer needed, so drop it from later checkpoints.
        return {"report": report, "batches": [], "files": []}

    async def approval_gate(self, state: ReviewState) -> Update:
        """Pause until a person decides. The node reruns on resume, so it has no side effects."""
        if self._settings.review_require_approval:
            answer = interrupt({"review_id": state["review_id"], "findings": state["report"].total})
            decision = ApprovalDecision.model_validate(answer)
        else:
            decision = ApprovalDecision(approved=True, reviewer="auto-publish")
        if not decision.approved:
            return {"decision": decision, "status": ReviewStatus.REJECTED}
        return {"decision": decision}

    @_instrumented
    async def publish_review(self, state: ReviewState) -> Update:
        result = await self._publisher.publish(state["report"], state["decision"])
        return {"publish_result": result, "status": ReviewStatus.PUBLISHED}

    async def handle_failure(self, state: ReviewState) -> Update:
        logger.error(
            "review ended without publishing",
            extra={"status": state["status"].value, "error": state["error"]},
        )
        return {"batches": [], "files": []}
