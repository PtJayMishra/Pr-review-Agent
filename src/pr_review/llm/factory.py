"""Provider selection, plus the cross-cutting wrapper: concurrency, deadline and tracing."""

from __future__ import annotations

import asyncio
import time

import langsmith
from pydantic import BaseModel

from pr_review.config import Settings
from pr_review.domain.errors import LLMTransientError
from pr_review.llm.anthropic_provider import AnthropicProvider
from pr_review.llm.langchain_provider import LangChainProvider
from pr_review.ports import LLMProvider, LLMResponse


class Pacer:
    """Spaces out request starts evenly, so that a per-minute quota is never exceeded."""

    def __init__(self, requests_per_minute: int) -> None:
        self._interval = 60 / requests_per_minute if requests_per_minute else 0.0
        self._next = 0.0

    async def wait(self) -> None:
        if not self._interval:
            return
        # No await between reading and writing, so concurrent callers get distinct turns.
        now = time.monotonic()
        turn = max(now, self._next)
        self._next = turn + self._interval
        await asyncio.sleep(turn - now)


class ManagedLLM:
    """Applies process-wide concurrency and rate limits across all agents and reviews."""

    def __init__(self, inner: LLMProvider, settings: Settings) -> None:
        self._inner = inner
        self._slots = asyncio.Semaphore(settings.llm_max_concurrency)
        self._pacer = Pacer(settings.llm_requests_per_minute)
        # The provider retries internally, so the overall deadline has to leave room for that.
        self._deadline = settings.llm_timeout_seconds * 2
        self._provider = settings.llm_provider
        self._model = settings.llm_model

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def generate[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], name: str
    ) -> LLMResponse[T]:
        # LangChain models trace themselves; a second "llm" run would double-count tokens.
        native = self._provider != "langchain"
        async with self._slots:
            await self._pacer.wait()
            with langsmith.trace(
                name,
                run_type="llm" if native else "chain",
                inputs={
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ]
                },
                metadata={"ls_provider": self._provider, "ls_model_name": self._model},
            ) as run:
                try:
                    async with asyncio.timeout(self._deadline):
                        response = await self._inner.generate(
                            system=system, user=user, schema=schema, name=name
                        )
                except TimeoutError as exc:
                    raise LLMTransientError(f"No answer within {self._deadline:.0f}s") from exc
                outputs: dict[str, object] = {
                    "messages": [
                        {"role": "assistant", "content": response.output.model_dump_json()}
                    ]
                }
                if native:
                    usage = response.usage
                    outputs["usage_metadata"] = {
                        "input_tokens": usage.input_tokens,
                        "output_tokens": usage.output_tokens,
                        "total_tokens": usage.input_tokens + usage.output_tokens,
                        "input_token_details": {"cache_read": usage.cache_read_tokens},
                    }
                run.end(outputs=outputs)
                return response


def build_llm(settings: Settings) -> LLMProvider:
    inner: LLMProvider = (
        AnthropicProvider(settings)
        if settings.llm_provider == "anthropic"
        else LangChainProvider(settings)
    )
    return ManagedLLM(inner, settings)
