"""Any other provider, through LangChain's init_chat_model ("provider:model")."""

from __future__ import annotations

import time
from typing import Any

from langchain_core import exceptions as lc
from pydantic import BaseModel

from pr_review.config import Settings
from pr_review.domain.errors import (
    LLMOutputError,
    LLMOutputTruncatedError,
    LLMPermanentError,
    LLMRefusalError,
    LLMTransientError,
    ReviewError,
)
from pr_review.domain.models import TokenUsage
from pr_review.ports import LLMResponse

_PERMANENT = (
    lc.ModelAuthenticationError,
    lc.ModelPermissionDeniedError,
    lc.ModelNotFoundError,
    lc.ModelInvalidRequestError,
    lc.ContextOverflowError,
)


class LangChainProvider:
    def __init__(self, settings: Settings, model: Any = None) -> None:
        if model is None:
            try:
                from langchain.chat_models import init_chat_model
            except ImportError as exc:
                raise LLMPermanentError(
                    "LLM_PROVIDER=langchain needs: pip install 'pr-review[langchain]'"
                ) from exc
            key = settings.llm_api_key
            # With no key given, the integration reads its own environment variable.
            credentials: dict[str, Any] = {"api_key": key.get_secret_value()} if key else {}
            model = init_chat_model(
                settings.llm_model,
                **credentials,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
                max_tokens=settings.llm_max_tokens,
            )
        self._model = model
        self._name = settings.llm_model

    async def aclose(self) -> None:
        return None

    async def generate[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], name: str
    ) -> LLMResponse[T]:
        started = time.perf_counter()
        structured = self._model.with_structured_output(
            schema, method="json_schema", include_raw=True
        )
        try:
            result = await structured.ainvoke([("system", system), ("human", user)])
        except Exception as exc:
            raise self._translate(exc) from exc

        raw = result["raw"]
        metadata = getattr(raw, "response_metadata", None) or {}
        finish = metadata.get("normalized_finish_reason")
        if finish == "length":
            raise LLMOutputTruncatedError("Output reached LLM_MAX_TOKENS")
        if finish in {"refusal", "content_filter"}:
            raise LLMRefusalError(f"The model declined this batch ({finish})")
        parsed = result["parsed"]
        if result["parsing_error"] is not None or not isinstance(parsed, schema):
            raise LLMOutputError(f"Output does not match the {schema.__name__} schema")
        usage = getattr(raw, "usage_metadata", None) or {}
        return LLMResponse(
            output=parsed,
            usage=TokenUsage(
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                cache_read_tokens=(usage.get("input_token_details") or {}).get("cache_read", 0),
            ),
            model=metadata.get("model_name", self._name),
            latency_seconds=time.perf_counter() - started,
        )

    def _translate(self, exc: Exception) -> ReviewError:
        message = f"{self._name}: {type(exc).__name__}"
        if isinstance(exc, lc.ModelRefusalError):
            return LLMRefusalError(message)
        # Integrations raise LangChain's normalised errors or, failing that, their SDK's own,
        # most of which carry an HTTP status. Other 4xx errors will not succeed on a retry.
        status = getattr(exc, "status_code", None)
        rejected = isinstance(status, int) and 400 <= status < 500 and status not in {408, 409, 429}
        if isinstance(exc, _PERMANENT) or rejected:
            return LLMPermanentError(f"{message}: {str(exc)[:300]}")
        return LLMTransientError(f"{message}: {str(exc)[:300]}")
