"""Traces must reach LangSmith as one tree with token counts, without any network access."""

import json
import logging
from types import SimpleNamespace

from langsmith import Client

from fakes import PR_URL, FakeGitHub, FakeLLM, bug_item
from pr_review.domain.models import ApprovalDecision
from pr_review.llm.factory import ManagedLLM
from pr_review.observability import _Formatter, _usage_only
from pr_review.service import create_service


class RecordingClient(Client):
    """Records runs instead of sending them."""

    def __init__(self, **kwargs):
        super().__init__(api_key="x", auto_batch_tracing=False, info={}, **kwargs)
        self.recorded: dict[str, dict] = {}
        self.feedback: list[dict] = []

    def create_run(self, name, inputs, run_type, **kwargs):
        self.recorded[str(kwargs["id"])] = {
            "name": name,
            "type": run_type,
            "inputs": inputs,
            **kwargs,
        }

    def update_run(self, run_id, **kwargs):
        self.recorded[str(run_id)].update({k: v for k, v in kwargs.items() if v is not None})

    def create_feedback(self, run_id=None, key="", **kwargs):
        self.feedback.append({"run_id": str(run_id), "key": key, **kwargs})


async def test_trace_tree_tokens_and_feedback(make_settings):
    settings = make_settings()
    llm = ManagedLLM(FakeLLM({"bug_agent": [bug_item()]}), settings)
    async with create_service(settings, github=FakeGitHub(), llm=llm) as service:
        client = service._tracing.client = RecordingClient()
        record = await service.start(PR_URL)
        record = await service.wait(record.review_id)
        decision = ApprovalDecision(approved=True, reviewer="m", finding_ids=[])
        await service.decide(record.review_id, decision)
        await service.wait(record.review_id)

    by_name = {run["name"]: run for run in client.recorded.values()}
    root = client.recorded[record.trace_id]
    assert root["name"] == "pr_review"
    llm_runs = [r for r in client.recorded.values() if r["type"] == "llm"]
    assert {r["name"] for r in llm_runs} == {"bug_agent", "security_agent", "style_agent"}
    assert all(str(r["trace_id"]) == record.trace_id for r in llm_runs)
    assert llm_runs[0]["outputs"]["usage_metadata"]["total_tokens"] == 110
    assert {"fetch_pr", "generate_report"} <= by_name.keys()
    (feedback,) = client.feedback
    assert (feedback["run_id"], feedback["score"]) == (record.trace_id, 0)


def test_hidden_content_keeps_token_counts():
    outputs = {"messages": ["code"], "usage_metadata": {"total_tokens": 3}}
    assert _usage_only(outputs) == {"usage_metadata": {"total_tokens": 3}}


def test_json_logs_include_extra_fields():
    record = logging.makeLogRecord({"msg": "hi", "levelname": "INFO", "batch": "b1"})
    entry = json.loads(_Formatter(True).format(record))
    assert SimpleNamespace(**entry).batch == "b1"
