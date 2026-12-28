"""Runs one agent over every batch. Batch failures are recorded, never raised, so that one bad
batch or one failing agent cannot discard the others' work."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from pr_review.agents.prompts import build_user_prompt
from pr_review.agents.specs import AgentSpec
from pr_review.domain.errors import LLMOutputTruncatedError, ReviewError, TransientError
from pr_review.domain.models import (
    AgentResult,
    BatchFailure,
    CodeBatch,
    Finding,
    PRMetadata,
    TokenUsage,
)
from pr_review.ports import LLMProvider

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _Outcome:
    findings: list[Finding] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    calls: int = 0
    latency: float = 0.0
    models: set[str] = field(default_factory=set)
    failure: BatchFailure | None = None


class ReviewAgent:
    def __init__(self, spec: AgentSpec, llm: LLMProvider) -> None:
        self.spec = spec
        self._llm = llm

    async def run(
        self,
        pr: PRMetadata,
        guidelines: str | None,
        batches: list[CodeBatch],
        previous: AgentResult | None = None,
    ) -> AgentResult:
        """Review the batches. Given a previous result, redo only its retryable failures."""
        done = set(previous.completed_batches) if previous else set()
        permanent = [f for f in previous.failures if not f.retryable] if previous else []
        skip = done | {f.batch_id for f in permanent}
        pending = [b for b in batches if b.id not in skip]

        outcomes = await asyncio.gather(*(self._review(pr, guidelines, b) for b in pending))

        result = previous.model_copy(deep=True) if previous else AgentResult(agent=self.spec.name)
        result.failures = permanent
        models = set(result.models)
        for batch, outcome in zip(pending, outcomes, strict=True):
            result.findings.extend(outcome.findings)
            result.usage += outcome.usage
            result.llm_calls += outcome.calls
            result.llm_latency_seconds += outcome.latency
            models |= outcome.models
            if outcome.failure:
                result.failures.append(outcome.failure)
            else:
                result.completed_batches.append(batch.id)
        result.models = sorted(models)
        return result

    async def _review(self, pr: PRMetadata, guidelines: str | None, batch: CodeBatch) -> _Outcome:
        outcome = _Outcome(calls=1)
        name = f"{self.spec.name.value}_agent"
        try:
            response = await self._llm.generate(
                system=self.spec.system_prompt,
                user=build_user_prompt(pr, guidelines, batch),
                schema=self.spec.schema,
                name=name,
            )
        except LLMOutputTruncatedError as exc:
            if len(batch.segments) > 1:
                return await self._split(pr, guidelines, batch, outcome)
            outcome.failure = _failure(batch, exc, retryable=False)
        except ReviewError as exc:
            outcome.failure = _failure(batch, exc, retryable=isinstance(exc, TransientError))
        except Exception as exc:  # an adapter bug must not take down the other agents
            logger.exception("unexpected agent error", extra={"agent": name, "batch": batch.id})
            outcome.failure = _failure(batch, exc, retryable=False)
        else:
            items = getattr(response.output, "findings", [])
            outcome.findings = [self.spec.to_finding(item) for item in items]
            outcome.usage = response.usage
            outcome.latency = response.latency_seconds
            outcome.models = {response.model}
        if outcome.failure:
            logger.warning(
                "agent batch failed",
                extra={"agent": name, "batch": batch.id, "error": outcome.failure.message},
            )
        return outcome

    async def _split(
        self, pr: PRMetadata, guidelines: str | None, batch: CodeBatch, outcome: _Outcome
    ) -> _Outcome:
        """The answer was too long for one response, so ask about each half separately."""
        middle = len(batch.segments) // 2
        halves = [
            batch.model_copy(update={"segments": part})
            for part in (batch.segments[:middle], batch.segments[middle:])
        ]
        for part in await asyncio.gather(*(self._review(pr, guidelines, h) for h in halves)):
            outcome.findings += part.findings
            outcome.usage += part.usage
            outcome.calls += part.calls
            outcome.latency += part.latency
            outcome.models |= part.models
            outcome.failure = outcome.failure or part.failure
        if outcome.failure:
            # The batch is retried as a whole; keeping these would duplicate them.
            if outcome.failure.retryable:
                outcome.findings = []
        return outcome


def _failure(batch: CodeBatch, exc: Exception, *, retryable: bool) -> BatchFailure:
    return BatchFailure(
        batch_id=batch.id,
        error_type=type(exc).__name__,
        message=str(exc)[:500],
        retryable=retryable,
    )
