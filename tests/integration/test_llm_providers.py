"""The real provider adapters. Claude runs through the actual SDK over a mock transport."""

import asyncio
import itertools
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from fakes import FakeLLM, bug_item
from pr_review.agents.schemas import BugReport, SecurityReport, StyleReport
from pr_review.domain.errors import (
    LLMOutputError,
    LLMOutputTruncatedError,
    LLMPermanentError,
    LLMRefusalError,
    LLMTransientError,
)
from pr_review.llm.anthropic_provider import AnthropicProvider
from pr_review.llm.factory import ManagedLLM
from pr_review.llm.langchain_provider import LangChainProvider


def sse(text: str, stop_reason: str = "end_turn") -> bytes:
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "content": [],
                "model": "claude-opus-5-6", "stop_reason": None, "stop_sequence": None,
                "usage": {"input_tokens": 50, "output_tokens": 1, "cache_read_input_tokens": 5},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 20},
        },
        {"type": "message_stop"},
    ]  # fmt: skip
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def provider_for(make_settings, handler, **settings):
    client = anthropic.AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicProvider(make_settings(**settings), client)


def stream(body: bytes):
    return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})


async def ask(provider, schema=BugReport):
    return await provider.generate(system="s", user="u", schema=schema, name="n")


async def test_anthropic_request_and_response(make_settings):
    sent = []

    def handler(request):
        sent.append((dict(request.headers), json.loads(request.content)))
        return stream(sse(json.dumps({"findings": [bug_item()]})))

    response = await ask(provider_for(make_settings, handler, llm_effort="high"))
    assert response.output.findings[0].title == bug_item()["title"]
    assert (response.usage.input_tokens, response.usage.output_tokens) == (55, 20)

    headers, body = sent[0]
    assert body["model"] == "claude-opus-5-6"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "high"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback" in headers["anthropic-beta"]
    # Current models reject these with a 400.
    assert not {"temperature", "top_p", "tool_choice"} & body.keys()


async def test_fallbacks_can_be_turned_off(make_settings):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return stream(sse('{"findings": []}'))

    await ask(provider_for(make_settings, handler, llm_refusal_fallbacks=False))
    assert "fallbacks" not in sent[0]


@pytest.mark.parametrize(
    ("text", "stop_reason", "error"),
    [
        ("", "refusal", LLMRefusalError),
        ('{"findings": [', "max_tokens", LLMOutputTruncatedError),
        ('{"findings": [', "schema_enforcement_failed", LLMOutputError),
        ('{"other": 1}', "end_turn", LLMOutputError),
    ],
)
async def test_unusable_answers(make_settings, text, stop_reason, error):
    provider = provider_for(make_settings, lambda r: stream(sse(text, stop_reason)))
    with pytest.raises(error):
        await ask(provider)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, LLMTransientError),
        (529, LLMTransientError),
        (500, LLMTransientError),
        (400, LLMPermanentError),
        (401, LLMPermanentError),
    ],
)
async def test_http_errors(make_settings, status, error):
    body = {"type": "error", "error": {"type": "x", "message": "m"}}
    provider = provider_for(make_settings, lambda r: httpx2.Response(status, json=body))
    with pytest.raises(error):
        await ask(provider)


async def test_connection_error(make_settings):
    def handler(request):
        raise httpx2.ConnectError("down")

    with pytest.raises(LLMTransientError):
        await ask(provider_for(make_settings, handler))


@pytest.mark.parametrize("schema", [BugReport, SecurityReport, StyleReport])
def test_schemas_fit_strict_structured_output(schema):
    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(anthropic.transform_schema(schema))


class FakeChatModel:
    def __init__(self, result):
        self.result = result

    def with_structured_output(self, schema, *, method, include_raw):
        assert (method, include_raw) == ("json_schema", True)
        return self

    async def ainvoke(self, messages):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def test_langchain_provider(make_settings):
    raw = SimpleNamespace(
        usage_metadata={"input_tokens": 3, "output_tokens": 4},
        response_metadata={"model_name": "other-model"},
    )
    good = {"parsed": BugReport(findings=[]), "raw": raw, "parsing_error": None}
    response = await ask(LangChainProvider(make_settings(), FakeChatModel(good)))
    assert (response.model, response.usage.output_tokens) == ("other-model", 4)

    bad = {"parsed": None, "raw": raw, "parsing_error": ValueError()}
    with pytest.raises(LLMOutputError):
        await ask(LangChainProvider(make_settings(), FakeChatModel(bad)))

    denied = Exception("no")
    denied.status_code = 401
    with pytest.raises(LLMPermanentError):
        await ask(LangChainProvider(make_settings(), FakeChatModel(denied)))
    with pytest.raises(LLMTransientError):
        await ask(LangChainProvider(make_settings(), FakeChatModel(TimeoutError())))


async def test_concurrency_limit_and_deadline(make_settings):
    inner = FakeLLM(delay=0.02)
    llm = ManagedLLM(inner, make_settings(llm_max_concurrency=2))
    await asyncio.gather(*(ask(llm) for _ in range(6)))
    assert inner.max_active == 2

    slow = ManagedLLM(FakeLLM(delay=5), make_settings(llm_timeout_seconds=0.02))
    with pytest.raises(LLMTransientError):
        await ask(slow)


async def test_requests_are_paced(make_settings):
    starts = []

    class Recording(FakeLLM):
        async def generate(self, **kwargs):
            starts.append(asyncio.get_running_loop().time())
            return await super().generate(**kwargs)

    # 600 per minute is one every 0.1 s.
    llm = ManagedLLM(Recording(), make_settings(llm_requests_per_minute=600))
    await asyncio.gather(*(ask(llm) for _ in range(4)))
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert min(gaps) > 0.05
    assert starts[-1] - starts[0] > 0.25
