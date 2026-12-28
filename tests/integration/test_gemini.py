"""Gemini through the real LangChain integration and Google SDK, against a local HTTP server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from fakes import bug_item
from pr_review.agents.schemas import BugReport, SecurityReport, StyleReport
from pr_review.config import Settings
from pr_review.domain.errors import (
    LLMOutputTruncatedError,
    LLMPermanentError,
    LLMRefusalError,
    LLMTransientError,
)
from pr_review.llm.langchain_provider import LangChainProvider

pytest.importorskip("langchain_google_genai")


@pytest.fixture
def gemini(make_settings, monkeypatch):
    replies: list[tuple[int, dict]] = []
    requests: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            key = self.headers["x-goog-api-key"]
            requests.append({"path": self.path, "key": key, "body": body})
            status, reply = replies.pop(0)
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    provider = LangChainProvider(
        make_settings(
            llm_provider="langchain",
            llm_model="google_genai:gemini-test",
            llm_api_key="gem-key",
            llm_max_retries=1,
        )
    )
    provider.replies, provider.requests = replies, requests
    yield provider
    server.shutdown()
    server.server_close()


def answer(text: str, finish: str = "STOP") -> tuple[int, dict]:
    return 200, {
        "candidates": [
            {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": finish}
        ],
        "usageMetadata": {
            "promptTokenCount": 40, "candidatesTokenCount": 9, "totalTokenCount": 49,
        },
        "modelVersion": "gemini-test",
    }  # fmt: skip


def failure(status: int, name: str) -> tuple[int, dict]:
    return status, {"error": {"code": status, "message": "m", "status": name}}


async def ask(provider, schema=BugReport):
    return await provider.generate(system="rules", user="code", schema=schema, name="n")


async def test_request_and_response(gemini):
    gemini.replies.append(answer(json.dumps({"findings": [bug_item()]})))
    response = await ask(gemini)
    assert response.output.findings[0].title == bug_item()["title"]
    assert (response.usage.input_tokens, response.usage.output_tokens) == (40, 9)
    (request,) = gemini.requests
    assert request["key"] == "gem-key"
    assert "gemini-test" in request["path"]
    config = request["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert "findings" in json.dumps(config)
    assert config["maxOutputTokens"] == 32_000


@pytest.mark.parametrize("schema", [SecurityReport, StyleReport])
async def test_other_agent_schemas_are_accepted_by_the_sdk(gemini, schema):
    gemini.replies.append(answer('{"findings": []}'))
    assert (await ask(gemini, schema)).output.findings == []


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (answer('{"findings": [', "MAX_TOKENS"), LLMOutputTruncatedError),
        (answer("", "SAFETY"), LLMRefusalError),
        (failure(400, "INVALID_ARGUMENT"), LLMPermanentError),
        (failure(403, "PERMISSION_DENIED"), LLMPermanentError),
        (failure(404, "NOT_FOUND"), LLMPermanentError),
        (failure(429, "RESOURCE_EXHAUSTED"), LLMTransientError),
        (failure(503, "UNAVAILABLE"), LLMTransientError),
    ],
)
async def test_failures(gemini, reply, error):
    gemini.replies += [reply] * 3
    with pytest.raises(error):
        await ask(gemini)


def test_model_needs_a_provider_prefix():
    with pytest.raises(ValueError, match="provider:model"):
        Settings(_env_file=None, llm_provider="langchain", llm_model="gemini-test")
