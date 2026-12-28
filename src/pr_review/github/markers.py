"""Hidden HTML markers that make publishing idempotent across runs and restarts."""

import re

_REVIEW = re.compile(r"<!-- pr-review:review:([0-9a-f]+) -->")
_FINDING = re.compile(r"<!-- pr-review:finding:([0-9a-f]+) -->")


def review_marker(review_id: str) -> str:
    return f"<!-- pr-review:review:{review_id} -->"


def finding_marker(finding_id: str) -> str:
    return f"<!-- pr-review:finding:{finding_id} -->"


def find_review_ids(body: str) -> list[str]:
    return _REVIEW.findall(body)


def find_finding_ids(body: str) -> list[str]:
    return _FINDING.findall(body)
