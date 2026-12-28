import pytest

from fakes import make_file, make_finding
from pr_review.review.validation import validate_findings


def check(finding, files=None):
    valid, rejected = validate_findings([finding], files or [make_file()], 0.5)
    return valid[0] if valid else rejected[0].reason


def test_correct_finding_is_kept_with_its_suggestion():
    finding = make_finding(
        suggested_code="    return sum(items) / len(items) if items else 0", replaces_lines=True
    )
    assert check(finding) == finding


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"path": "other.py"}, "not part of the reviewed diff"),
        ({"evidence": "return items[0]"}, "does not appear"),
        ({"evidence": "  \n"}, "does not appear"),
        ({"evidence": "items"}, "does not appear"),
        ({"confidence": 0.3}, "confidence"),
        ({"recommendation": ""}, "not actionable"),
    ],
)
def test_ungrounded_findings_are_rejected(overrides, reason):
    assert reason in check(make_finding(**overrides))


def test_wrong_line_is_corrected_from_the_quote_and_suggestion_is_downgraded():
    result = check(
        make_finding(start_line=3, end_line=3, suggested_code="    pass", replaces_lines=True)
    )
    assert (result.start_line, result.end_line) == (11, 11)
    assert result.suggested_code == "    pass"
    assert not result.replaces_lines


def test_multi_line_quote_with_copied_gutter_matches():
    quote = '+    6 |     row = conn.execute(query).fetchone()\n+    7 |     return row["id"]'
    result = check(make_finding(evidence=quote, start_line=6, end_line=7))
    assert (result.start_line, result.end_line) == (6, 7)


def test_nearest_of_several_matches_wins():
    lines = ["do_work()", "a = 1", "b = 2", "c = 3", "d = 4", "do_work()"]
    patch = "@@ -0,0 +1,6 @@\n" + "\n".join("+" + line for line in lines)
    result = check(
        make_finding(evidence="do_work()", start_line=5, end_line=5), [make_file(patch=patch)]
    )
    assert result.start_line == 6


def test_range_is_clamped_to_one_hunk():
    result = check(make_finding(end_line=40, suggested_code="    x", replaces_lines=True))
    assert (result.start_line, result.end_line) == (11, 11)
    assert not result.replaces_lines


def test_suggestion_with_lost_indentation_is_not_offered_as_replacement():
    result = check(make_finding(suggested_code="return 0", replaces_lines=True))
    assert result.suggested_code == "return 0"
    assert not result.replaces_lines


def test_suggestion_equal_to_the_original_is_dropped():
    result = check(
        make_finding(suggested_code="    return sum(items) / len(items)", replaces_lines=True)
    )
    assert result.suggested_code is None


def test_placeholder_is_never_offered_as_replacement():
    patch = '@@ -0,0 +1,1 @@\n+KEY = "[REDACTED:aws-access-key]"'
    result = check(
        make_finding(
            evidence='KEY = "[REDACTED:aws-access-key]"',
            start_line=1,
            end_line=1,
            suggested_code='KEY = os.environ["KEY"]',
            replaces_lines=True,
        ),
        [make_file(patch=patch)],
    )
    assert not result.replaces_lines
