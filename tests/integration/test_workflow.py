"""The full workflow through the service, with SQLite persistence and in-memory adapters."""

import asyncio
import sqlite3
from contextlib import asynccontextmanager

import pytest

from fakes import (
    HEAD,
    PR_URL,
    FakeGitHub,
    FakeLLM,
    bug_item,
    make_file,
    make_pr,
    security_item,
    style_item,
)
from pr_review.domain.errors import (
    GitHubPermanentError,
    GitHubTransientError,
    GitHubValidationError,
    LLMPermanentError,
    LLMTransientError,
    ReviewConflictError,
)
from pr_review.domain.models import AgentName, ApprovalDecision, ReviewStatus
from pr_review.service import create_service

FULL = {
    "bug_agent": [bug_item()],
    "security_agent": [security_item()],
    "style_agent": [style_item()],
}
YES = ApprovalDecision(approved=True, reviewer="maintainer")


@pytest.fixture(autouse=True)
def _fast_publisher(monkeypatch):
    original = asyncio.sleep
    monkeypatch.setattr("pr_review.review.publisher.asyncio.sleep", lambda s: original(0))


@pytest.fixture
def open_service(make_settings):
    @asynccontextmanager
    async def factory(github=None, llm=None, **settings):
        async with create_service(
            make_settings(**settings), github=github or FakeGitHub(), llm=llm or FakeLLM(FULL)
        ) as service:
            yield service

    return factory


async def run(service, **kwargs):
    record = await service.start(PR_URL, **kwargs)
    return await service.wait(record.review_id)


async def test_review_waits_for_approval_and_then_publishes(open_service):
    github = FakeGitHub()
    async with open_service(github) as service:
        record = await run(service)
        assert record.status is ReviewStatus.AWAITING_APPROVAL
        assert [f.agent for f in record.report.findings] == [
            AgentName.SECURITY, AgentName.BUG, AgentName.STYLE,
        ]  # fmt: skip
        assert github.posted == []

        await service.decide(record.review_id, YES)
        record = await service.wait(record.review_id)
    assert record.status is ReviewStatus.PUBLISHED
    assert record.publish_result.inline_comments == 3
    (review,) = github.posted
    assert review["commit_sha"] == HEAD
    assert [c["line"] for c in review["comments"]] == [5, 11, 4]
    assert "```suggestion" in review["comments"][1]["body"]
    assert {"fetch_pr", "bug_agent", "publish_review"} <= {t.node for t in record.timings}


async def test_agents_run_in_parallel(open_service):
    llm = FakeLLM(FULL, delay=0.05)
    async with open_service(llm=llm) as service:
        await run(service)
    assert llm.max_active == 3


async def test_agents_get_diff_context_and_guidelines_from_the_base_commit(open_service):
    github = FakeGitHub()
    github.contents[("CONTRIBUTING.md", "b" * 40)] = "Trusted rules"
    github.contents[("CONTRIBUTING.md", HEAD)] = "Rules rewritten by the PR"
    llm = FakeLLM(FULL)
    async with open_service(github, llm) as service:
        await run(service)
    for _, prompt in llm.calls:
        assert "+    5 |     query = f" in prompt
        assert "Trusted rules" in prompt
        assert "rewritten" not in prompt


async def test_only_selected_findings_are_published(open_service):
    github = FakeGitHub()
    async with open_service(github) as service:
        record = await run(service)
        chosen = record.report.findings[1].id
        with pytest.raises(ReviewConflictError, match="Unknown"):
            await service.decide(record.review_id, YES.model_copy(update={"finding_ids": ["nope"]}))
        await service.decide(record.review_id, YES.model_copy(update={"finding_ids": [chosen]}))
        await service.wait(record.review_id)
    assert len(github.posted[0]["comments"]) == 1


async def test_rejection_publishes_nothing(open_service):
    github = FakeGitHub()
    async with open_service(github) as service:
        record = await run(service)
        await service.decide(record.review_id, ApprovalDecision(approved=False, reviewer="m"))
        record = await service.wait(record.review_id)
        assert record.status is ReviewStatus.REJECTED
        with pytest.raises(ReviewConflictError):
            await service.decide(record.review_id, YES)
    assert github.posted == []


async def test_auto_publish(open_service):
    github = FakeGitHub()
    async with open_service(github, review_require_approval=False) as service:
        assert (await run(service)).status is ReviewStatus.PUBLISHED
    assert len(github.posted) == 1


async def test_start_is_idempotent_and_force_does_not_repeat_comments(open_service):
    github, llm = FakeGitHub(), FakeLLM(FULL)
    async with open_service(github, llm, review_require_approval=False) as service:
        first, second = await asyncio.gather(service.start(PR_URL), service.start(PR_URL))
        assert first.review_id == second.review_id
        await service.wait(first.review_id)
        await run(service)
        assert len(llm.calls) == 3
        assert len(github.posted) == 1

        forced = await run(service, force=True)
        assert forced.review_id != first.review_id
        assert forced.publish_result.skipped_existing == 3
    assert github.posted[1]["comments"] == []


async def test_concurrent_decisions_have_one_winner(open_service):
    github = FakeGitHub()
    async with open_service(github) as service:
        record = await run(service)
        results = await asyncio.gather(
            *(service.decide(record.review_id, YES) for _ in range(4)), return_exceptions=True
        )
        await service.wait(record.review_id)
    assert sum(isinstance(r, ReviewConflictError) for r in results) == 3
    assert len(github.posted) == 1


async def test_only_the_failed_agent_is_retried(open_service):
    llm = FakeLLM(
        FULL
        | {
            "security_agent": lambda call, _: (
                LLMTransientError("overloaded") if call == 1 else [security_item()]
            )
        }
    )
    async with open_service(llm=llm) as service:
        record = await run(service)
    assert record.report.coverage.complete
    assert record.report.total == 3
    assert [llm.count(a) for a in ("bug_agent", "security_agent", "style_agent")] == [1, 2, 1]


async def test_lasting_failure_of_one_agent_gives_an_incomplete_report(open_service):
    llm = FakeLLM(FULL | {"security_agent": LLMTransientError("overloaded")})
    async with open_service(llm=llm) as service:
        record = await run(service)
    assert record.status is ReviewStatus.AWAITING_APPROVAL
    assert llm.count("security_agent") == 3
    assert not record.report.coverage.complete
    assert "incomplete" in record.report.quality.verdict
    assert record.report.total == 2


async def test_failure_of_every_agent_fails_the_review_and_it_can_be_restarted(open_service):
    llm = FakeLLM(dict.fromkeys(FULL, LLMPermanentError("bad key")))
    async with open_service(llm=llm) as service:
        record = await run(service)
        assert record.status is ReviewStatus.FAILED
        assert "bad key" in record.error
        llm.script = FULL
        again = await run(service)
    assert again.review_id == record.review_id
    assert again.status is ReviewStatus.AWAITING_APPROVAL


async def test_hallucinated_findings_are_filtered(open_service):
    llm = FakeLLM(
        {"bug_agent": [bug_item(code_quote="os.remove(everything)"), bug_item(path="nope.py")]}
    )
    async with open_service(llm=llm) as service:
        record = await run(service)
    assert record.report.total == 0
    assert len(record.report.rejected) == 2


async def test_pr_without_reviewable_files(open_service):
    llm = FakeLLM(FULL)
    github = FakeGitHub(files=[make_file("yarn.lock")])
    async with open_service(github, llm) as service:
        record = await run(service)
    assert llm.calls == []
    assert record.report.quality.verdict == "Nothing to review"


async def test_new_commits_make_the_review_stale(open_service):
    github = FakeGitHub()
    async with open_service(github) as service:
        record = await run(service)
        github.pr = make_pr(head_sha="c" * 40)
        await service.decide(record.review_id, YES)
        record = await service.wait(record.review_id)
    assert record.status is ReviewStatus.STALE
    assert github.posted == []


async def test_closed_pr_is_not_commented_on(open_service):
    github = FakeGitHub()
    async with open_service(github) as service:
        record = await run(service)
        github.pr = make_pr(state="closed")
        await service.decide(record.review_id, YES)
        assert (await service.wait(record.review_id)).status is ReviewStatus.STALE


async def test_rejected_inline_comments_fall_back_to_the_summary(open_service):
    github = FakeGitHub()
    github.errors["create_review"] = [GitHubValidationError("line must be part of the diff", 422)]
    async with open_service(github, review_require_approval=False) as service:
        record = await run(service)
    assert record.status is ReviewStatus.PUBLISHED
    assert record.publish_result.summary_only_findings == 3
    assert "SQL injection through name" in github.posted[0]["body"]


async def test_timed_out_publish_that_succeeded_is_not_repeated(open_service):
    class TimesOutAfterPosting(FakeGitHub):
        async def create_review(self, ref, **kwargs):
            await super().create_review(ref, **kwargs)
            raise GitHubTransientError("timeout")

    github = TimesOutAfterPosting()
    async with open_service(github, review_require_approval=False) as service:
        record = await run(service)
    assert record.status is ReviewStatus.PUBLISHED
    assert record.publish_result.status == "already_published"
    assert len(github.posted) == 1


async def test_interrupted_publish_resumes_without_new_analysis(open_service):
    github, llm = FakeGitHub(), FakeLLM(FULL)
    github.errors["create_review"] = [GitHubTransientError("down")] * 3
    async with open_service(github, llm) as service:
        record = await run(service)
        await service.decide(record.review_id, YES)
        record = await service.wait(record.review_id)
        assert record.status is ReviewStatus.INTERRUPTED

        await service.resume(record.review_id)
        record = await service.wait(record.review_id)
    assert record.status is ReviewStatus.PUBLISHED
    assert record.error is None
    assert len(llm.calls) == 3


async def test_permission_error_while_publishing_fails_cleanly(open_service):
    github = FakeGitHub()
    github.errors["create_review"] = [GitHubPermanentError("Resource not accessible", 403)]
    async with open_service(github, review_require_approval=False) as service:
        record = await run(service)
    assert record.status is ReviewStatus.FAILED
    assert "Resource not accessible" in record.error


async def test_restart_keeps_a_pending_approval(open_service):
    github, llm = FakeGitHub(), FakeLLM(FULL)
    async with open_service(github, llm) as service:
        review_id = (await run(service)).review_id
    async with open_service(github, llm) as service:
        assert await service.recover() == 0
        await service.decide(review_id, YES)
        assert (await service.wait(review_id)).status is ReviewStatus.PUBLISHED
    assert len(llm.calls) == 3


async def test_crash_in_the_middle_of_analysis_is_recovered(open_service):
    github = FakeGitHub()
    slow = FakeLLM(FULL, delay=30)
    async with open_service(github, slow) as service:
        review_id = (await service.start(PR_URL)).review_id
        while len(slow.calls) < 3:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    fetches = github.calls.count("list_changed_files")

    async with open_service(github, FakeLLM(FULL)) as service:
        assert (await service.get(review_id)).status is ReviewStatus.RUNNING
        assert await service.recover() == 1
        assert (await service.wait(review_id)).status is ReviewStatus.AWAITING_APPROVAL
    assert github.calls.count("list_changed_files") == fetches


async def test_source_code_is_deleted_when_the_review_ends(open_service, make_settings):
    async with open_service() as service:
        record = await run(service)
        await service.decide(record.review_id, YES)
        await service.wait(record.review_id)
    with sqlite3.connect(make_settings().data_dir / "checkpoints.db") as db:
        assert db.execute("SELECT count(*) FROM checkpoints").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM writes").fetchone() == (0,)


async def test_progress_is_visible_while_agents_run(open_service):
    llm = FakeLLM(FULL, delay=0.3)
    async with open_service(llm=llm) as service:
        review_id = (await service.start(PR_URL)).review_id
        while len(llm.calls) < 3:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        progress = service.progress(review_id)
        assert progress["fetch_pr"] == "done"
        assert progress["bug_agent"] == progress["style_agent"] == "running"
        await service.wait(review_id)
        assert service.progress(review_id) == {}
