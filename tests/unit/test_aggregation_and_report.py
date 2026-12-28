from fakes import make_finding, make_pr
from pr_review.domain.models import (
    AgentName,
    AgentResult,
    BatchFailure,
    Coverage,
    Severity,
)
from pr_review.review.aggregation import aggregate
from pr_review.review.markdown import full_report, inline_comment, safe_text, summary_body
from pr_review.review.report import build_report


def report_for(findings, failures=()):
    return build_report(
        review_id="abc123",
        pr=make_pr(title="Hi @team <b>"),
        findings=findings,
        rejected=[],
        duplicates_removed=0,
        coverage=Coverage(files_changed=1, files_reviewed=1, skipped=[], failures=list(failures)),
        results=[AgentResult(agent=a) for a in AgentName],
    )


def test_cross_agent_duplicates_are_merged_and_keep_the_most_severe():
    bug = make_finding(title="SQL injection in name query", start_line=5, end_line=5)
    security = make_finding(
        agent=AgentName.SECURITY,
        category="sql_injection",
        title="SQL injection through the name query",
        start_line=5,
        end_line=6,
        severity=Severity.CRITICAL,
    )
    findings, removed = aggregate([bug, security])
    assert removed == 1
    assert findings[0].agent is AgentName.SECURITY
    assert findings[0].also_reported_by == [AgentName.BUG]


def test_different_issues_on_one_line_are_both_kept():
    findings, removed = aggregate(
        [make_finding(), make_finding(title="Result is a float, not Decimal", category="logic")]
    )
    assert (len(findings), removed) == (2, 0)


def test_same_title_far_apart_is_not_a_duplicate():
    findings, _ = aggregate([make_finding(), make_finding(start_line=50, end_line=50)])
    assert len(findings) == 2
    assert findings[0].id != findings[1].id


def test_order_is_by_severity():
    levels = [Severity.LOW, Severity.CRITICAL, Severity.MEDIUM, Severity.HIGH]
    findings, _ = aggregate(
        [make_finding(severity=s, start_line=i * 20, end_line=i * 20) for i, s in enumerate(levels)]
    )
    assert [f.severity for f in findings] == list(Severity)


def test_id_survives_moved_lines_and_new_wording():
    (a,), _ = aggregate([make_finding()])
    (b,), _ = aggregate([make_finding(start_line=80, end_line=80, title="Empty input crashes")])
    assert a.id == b.id


def test_report_counts_and_verdict():
    report = report_for([make_finding(severity=Severity.HIGH), make_finding()])
    assert report.total == 2
    assert report.severity_counts == {"critical": 0, "high": 1, "medium": 1, "low": 0}
    assert report.quality.score == 73
    assert report.quality.verdict == "Needs changes"


def test_incomplete_review_is_never_presented_as_clean():
    report = report_for([], failures=["security agent could not review a.py: timeout"])
    assert "incomplete" in report.quality.verdict
    assert "timeout" in summary_body(report, [], [], 0)


def test_batch_failure_model_is_reported_per_agent():
    result = AgentResult(
        agent=AgentName.BUG,
        failures=[BatchFailure(batch_id="b1", error_type="E", message="m", retryable=True)],
    )
    assert result.has_retryable_failures


def test_untrusted_text_is_neutralised():
    text = safe_text("ping @admin ![x](http://t/p.png) <img src=x> `List<@T>` <!-- pr-review -->")
    assert "@admin" not in text
    assert "![" not in text
    assert "<img" not in text
    assert "<!--" not in text
    assert "`List<@T>`" in text


def test_inline_comment_shape():
    finding = make_finding(
        id="f1", start_line=10, suggested_code="```\nx\n```", replaces_lines=True
    )
    comment = inline_comment(finding)
    assert (comment["start_line"], comment["line"], comment["side"]) == (10, 11, "RIGHT")
    assert "````suggestion\n```\nx\n```\n````" in comment["body"]
    assert comment["body"].endswith("<!-- pr-review:finding:f1 -->")
    assert "start_line" not in inline_comment(make_finding(id="f2"))


def test_suggested_code_cannot_forge_markers():
    finding = make_finding(id="f1", suggested_code="<!-- pr-review:finding:dead -->")
    assert "<!-- pr-review:finding:dead -->" not in inline_comment(finding)["body"]


def test_summary_respects_the_size_limit():
    findings = [make_finding(id=f"{n:x}", description="x" * 5_000) for n in range(30)]
    body = summary_body(report_for(findings), findings, findings, 0)
    assert len(body) < 65_536
    assert "did not fit" in body


def test_full_report_groups_by_agent():
    text = full_report(report_for([make_finding(id="f1")]))
    assert text.index("## Bug detection (1)") < text.index("## Security analysis (0)")
    assert "`app/db.py:11`" in text
