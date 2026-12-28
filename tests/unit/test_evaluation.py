import pytest
from langsmith.evaluation.evaluator import DynamicRunEvaluator

from fakes import FakeLLM, make_finding
from pr_review.domain.models import AgentName
from pr_review.evaluation.dataset import CaseGateway, load_cases
from pr_review.evaluation.metrics import consistency, false_positive_rate, recall, score_case
from pr_review.evaluation.run import run_evaluation

CASES = load_cases()


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
async def test_labels_point_at_lines_inside_the_diff(case):
    from pr_review.domain.diff import parse_patch

    gateway = CaseGateway(case)
    files = {f.path: f for f in await gateway.list_changed_files(gateway.ref)}
    for expected in case.expected:
        assert case.line_of(expected) in parse_patch(files[expected.path].patch).new_side()


def finding_for(case, **overrides):
    expected = case.expected[0]
    line = case.line_of(expected)
    values = {
        "agent": expected.agent,
        "category": expected.categories[0],
        "path": expected.path,
        "start_line": line,
        "end_line": line,
    }
    return make_finding(**(values | overrides))


def test_scoring():
    case = next(c for c in CASES if c.id == "sql_injection")
    right = finding_for(case)
    wrong = finding_for(case, category="xss")
    style = finding_for(case, agent=AgentName.STYLE, category="naming")

    perfect = score_case(case, [right, style])
    assert not perfect.missed and not perfect.false_positives
    poor = score_case(case, [wrong])
    assert len(poor.missed) == len(poor.false_positives) == 1

    assert recall([perfect, poor], AgentName.SECURITY) == 0.5
    assert recall([perfect], AgentName.BUG) is None
    assert false_positive_rate([perfect, poor]) == 0.5


def test_consistency():
    a, b = make_finding(), make_finding(start_line=2, end_line=2)
    assert consistency([[a]]) is None
    assert consistency([[a], [a]]) == 1
    assert consistency([[a, b], [a]]) == 0.5
    assert consistency([[], []]) == 1


async def test_evaluation_runs_the_real_graph(make_settings, capsys):
    metrics = await run_evaluation(make_settings(), repetitions=2, llm=FakeLLM())
    # A reviewer that never finds anything has no recall, no false positives, and is consistent.
    assert metrics["security_recall"] == 0
    assert metrics["bug_recall"] == 0
    assert metrics["false_positive_rate"] is None
    assert metrics["consistency"] == 1
    assert "ERROR" not in capsys.readouterr().out


def test_langsmith_accepts_an_async_evaluator_with_named_arguments():
    async def evaluate(inputs, outputs):
        return {"results": []}

    assert DynamicRunEvaluator(evaluate).is_async
