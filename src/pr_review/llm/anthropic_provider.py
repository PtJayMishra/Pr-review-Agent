"""Claude through the official Anthropic SDK, using JSON-schema structured output."""

from __future__ import annotations

import time
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from pr_review.config import Settings
from pr_review.domain.errors import (
    LLMOutputError,
    LLMOutputTruncatedError,
    LLMPermanentError,
    LLMRefusalError,
    LLMTransientError,
)
from pr_review.domain.models import TokenUsage
from pr_review.ports import LLMResponse

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None) -> None:
        key = settings.anthropic_api_key
        # With no key given, the SDK resolves credentials itself (env, profile, federation).
        self._client = client or anthropic.AsyncAnthropic(
            api_key=key.get_secret_value() if key else None,
            base_url=settings.anthropic_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
        self._model = settings.llm_model
        self._max_tokens = settings.llm_max_tokens
        self._effort = settings.llm_effort
        # Security-review prompts occasionally trip safety classifiers. A server-side fallback
        # lets another model answer within the same request instead of losing the batch.
        self._extra: dict[str, Any] = (
            {"betas": [_FALLBACK_BETA], "fallbacks": "default"}
            if settings.llm_refusal_fallbacks
            else {}
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def generate[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], name: str
    ) -> LLMResponse[T]:
        started = time.perf_counter()
        try:
            async with self._client.beta.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                thinking={"type": "adaptive"},
                output_config={
                    "effort": self._effort,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(schema),
                    },
                },
                **self._extra,
            ) as stream:
                message = await stream.get_final_message()
        except (
            anthropic.RateLimitError,
            anthropic.InternalServerError,
            anthropic.APIConnectionError,  # includes timeouts
        ) as exc:
            raise LLMTransientError(f"Anthropic: {type(exc).__name__}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500 or exc.status_code in {408, 409, 429}:
                raise LLMTransientError(f"Anthropic: HTTP {exc.status_code}") from exc
            raise LLMPermanentError(f"Anthropic: HTTP {exc.status_code}: {exc.message}") from exc
        except anthropic.APIError as exc:  # an error event in the middle of a stream
            raise LLMTransientError(f"Anthropic: {type(exc).__name__}") from exc
        except (anthropic.AnthropicError, TypeError) as exc:  # no usable credentials
            raise LLMPermanentError(f"Anthropic client error: {exc}") from exc

        if message.stop_reason == "refusal":
            category = getattr(message.stop_details, "category", None)
            raise LLMRefusalError(f"The model declined this batch (category: {category})")
        if message.stop_reason == "max_tokens":
            raise LLMOutputTruncatedError("Output reached LLM_MAX_TOKENS")
        if message.stop_reason != "end_turn":
            raise LLMOutputError(f"No usable output (stop reason: {message.stop_reason})")

        texts = [block.text for block in message.content if block.type == "text"]
        return LLMResponse(
            output=_parse(schema, texts),
            usage=TokenUsage(
                input_tokens=message.usage.input_tokens
                + (message.usage.cache_creation_input_tokens or 0)
                + (message.usage.cache_read_input_tokens or 0),
                output_tokens=message.usage.output_tokens,
                cache_read_tokens=message.usage.cache_read_input_tokens or 0,
            ),
            model=message.model,
            latency_seconds=time.perf_counter() - started,
        )


def _parse[T: BaseModel](schema: type[T], texts: list[str]) -> T:
    # After a mid-stream fallback the JSON may be one continued text or restarted in the last
    # block, so try both readings.
    for candidate in ("".join(texts), texts[-1] if texts else ""):
        try:
            return schema.model_validate_json(candidate)
        except ValidationError:
            continue
    raise LLMOutputError(f"Output does not match the {schema.__name__} schema")
