import pytest

from fakes import FakeLLM, bug_item, make_pr, style_item
from pr_review.agents.prompts import build_user_prompt
from pr_review.agents.runner import ReviewAgent
from pr_review.agents.specs import AGENT_SPECS
from pr_review.domain.errors import LLMOutputTruncatedError, LLMRefusalError, LLMTransientError
from pr_review.domain.models import AgentName, CodeBatch, Severity


def batch(name: str, *segments: str) -> CodeBatch:
    return CodeBatch(id=name, paths=["app/db.py"], segments=list(segments) or [name])


async def test_failed_batch_does_not_lose_the_others_and_only_it_is_retried():
    def flaky(call, user):
        return LLMTransientError("overloaded") if "two" in user and call <= 2 else [bug_item()]

    llm = FakeLLM({"bug_agent": flaky})
    agent = ReviewAgent(AGENT_SPECS[AgentName.BUG], llm)
    batches = [batch("one"), batch("two")]

    first = await agent.run(make_pr(), None, batches)
    assert first.completed_batches == ["one"]
    assert first.has_retryable_failures

    second = await agent.run(make_pr(), None, batches, first)
    assert second.completed_batches == ["one", "two"]
    assert not second.failures
    assert len(second.findings) == 2
    assert llm.count("bug_agent") == 3
    assert second.usage.input_tokens == 200


@pytest.mark.parametrize("error", [LLMRefusalError("declined"), KeyError("adapter bug")])
async def test_permanent_failure_is_not_retried(error):
    llm = FakeLLM({"bug_agent": error})
    agent = ReviewAgent(AGENT_SPECS[AgentName.BUG], llm)
    first = await agent.run(make_pr(), None, [batch("one")])
    assert not first.has_retryable_failures
    second = await agent.run(make_pr(), None, [batch("one")], first)
    assert len(second.failures) == 1
    assert llm.count("bug_agent") == 1


async def test_truncated_batch_is_split():
    def by_size(call, user):
        both = "left" in user and "right" in user
        return LLMOutputTruncatedError("too long") if both else [bug_item()]

    llm = FakeLLM({"bug_agent": by_size})
    agent = ReviewAgent(AGENT_SPECS[AgentName.BUG], llm)
    result = await agent.run(make_pr(), None, [batch("b", "left", "right")])
    assert (len(result.findings), result.llm_calls, result.failures) == (2, 3, [])


async def test_style_severity_is_capped_and_values_are_clamped():
    llm = FakeLLM({"style_agent": [style_item(severity="critical", confidence=7, end_line=1)]})
    result = await ReviewAgent(AGENT_SPECS[AgentName.STYLE], llm).run(make_pr(), None, [batch("b")])
    finding = result.findings[0]
    assert finding.severity is Severity.MEDIUM
    assert finding.confidence == 1
    assert finding.end_line == finding.start_line


def test_prompt_boundary_is_unpredictable_and_guidelines_are_included():
    prompts = [build_user_prompt(make_pr(), "Use tabs.", batch("code")) for _ in range(2)]
    assert prompts[0] != prompts[1]
    assert "Use tabs." in prompts[0]
