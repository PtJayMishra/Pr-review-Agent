"""In-memory stand-ins for the two external systems, and builders for test data."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from pr_review.domain.models import (
    AgentName,
    ChangedFile,
    Finding,
    PRMetadata,
    PullRequestRef,
    RepositoryInfo,
    Severity,
    TokenUsage,
)
from pr_review.github.markers import find_finding_ids, find_review_ids
from pr_review.ports import ExistingFeedback, LLMResponse

REF = PullRequestRef(owner="acme", repo="shop", number=7)
PR_URL = "https://github.com/acme/shop/pull/7"
HEAD = "a" * 40

SOURCE = """import sqlite3


def find(conn, name):
    query = f"SELECT * FROM users WHERE name = '{name}'"
    row = conn.execute(query).fetchone()
    return row["id"]


def total(items):
    return sum(items) / len(items)
"""
PATCH = "@@ -0,0 +1,11 @@\n" + "\n".join("+" + line for line in SOURCE.splitlines())


def make_pr(**overrides: Any) -> PRMetadata:
    values: dict[str, Any] = {
        "ref": REF,
        "title": "Add lookup",
        "body": "Adds a lookup.",
        "author": "dev",
        "state": "open",
        "draft": False,
        "base_ref": "main",
        "base_sha": "b" * 40,
        "head_ref": "feature",
        "head_sha": HEAD,
        "changed_files": 1,
        "additions": 11,
        "deletions": 0,
        "html_url": PR_URL,
        "repository": RepositoryInfo(
            full_name="acme/shop", private=True, default_branch="main", language="Python"
        ),
    }
    return PRMetadata(**(values | overrides))


def make_file(path: str = "app/db.py", patch: str | None = PATCH, **overrides: Any) -> ChangedFile:
    values: dict[str, Any] = {"status": "added", "additions": 11, "deletions": 0}
    return ChangedFile(path=path, patch=patch, **(values | overrides))


def make_finding(**overrides: Any) -> Finding:
    values: dict[str, Any] = {
        "agent": AgentName.BUG,
        "category": "edge_case",
        "title": "Division by zero for an empty list",
        "description": "len(items) is 0 for an empty list.",
        "explanation": "total([]) raises ZeroDivisionError.",
        "path": "app/db.py",
        "start_line": 11,
        "end_line": 11,
        "severity": Severity.MEDIUM,
        "confidence": 0.9,
        "evidence": "return sum(items) / len(items)",
        "recommendation": "Return 0 for an empty list.",
    }
    return Finding(**(values | overrides))


def bug_item(**overrides: Any) -> dict[str, Any]:
    return {
        "path": "app/db.py",
        "start_line": 11,
        "end_line": 11,
        "code_quote": "    return sum(items) / len(items)",
        "category": "edge_case",
        "severity": "medium",
        "title": "Division by zero for an empty list",
        "description": "len(items) is 0 for an empty list.",
        "explanation": "total([]) raises ZeroDivisionError.",
        "fix": "Return 0 for an empty list.",
        "suggested_code": "    return sum(items) / len(items) if items else 0",
        "suggestion_replaces_lines": True,
        "confidence": 0.9,
    } | overrides


def security_item(**overrides: Any) -> dict[str, Any]:
    return {
        "path": "app/db.py",
        "start_line": 5,
        "end_line": 5,
        "code_quote": "query = f\"SELECT * FROM users WHERE name = '{name}'\"",
        "category": "sql_injection",
        "severity": "critical",
        "cwe": "CWE-89",
        "title": "SQL injection through name",
        "description": "name is interpolated into the query.",
        "attack_path": "Callers pass user input as name.",
        "impact": "Read or change any row.",
        "remediation": "Bind name as a parameter.",
        "suggested_code": None,
        "suggestion_replaces_lines": False,
        "confidence": 0.97,
    } | overrides


def style_item(**overrides: Any) -> dict[str, Any]:
    return {
        "path": "app/db.py",
        "start_line": 4,
        "end_line": 4,
        "code_quote": "def find(conn, name):",
        "category": "naming",
        "severity": "low",
        "title": "Vague function name",
        "description": "find does not say what it finds.",
        "explanation": "Readers must open the body.",
        "improvement": "Rename it to find_user_id.",
        "suggested_code": "def find_user_id(conn, name):",
        "suggestion_replaces_lines": True,
        "confidence": 0.7,
    } | overrides


Script = dict[str, list[dict[str, Any]] | Exception | Callable[[int, str], Any]]


class FakeLLM:
    """Answers by agent name. A script value is a findings list, an exception to raise, or a
    function of (call number for that agent, user prompt) that returns either."""

    def __init__(self, script: Script | None = None, delay: float = 0) -> None:
        self.script: Script = script or {}
        self.delay = delay
        self.calls: list[tuple[str, str]] = []
        self.active = self.max_active = 0

    def count(self, name: str) -> int:
        return sum(call[0] == name for call in self.calls)

    async def generate(self, *, system: str, user: str, schema: Any, name: str) -> LLMResponse[Any]:
        self.calls.append((name, user))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        answer: Any = self.script.get(name, [])
        if callable(answer):
            answer = answer(self.count(name), user)
        if isinstance(answer, Exception):
            raise answer
        return LLMResponse(
            output=schema.model_validate({"findings": answer}),
            usage=TokenUsage(input_tokens=100, output_tokens=10),
            model="fake-model",
            latency_seconds=0.01,
        )

    async def aclose(self) -> None:
        return None


class FakeGitHub:
    def __init__(
        self,
        pr: PRMetadata | None = None,
        files: list[ChangedFile] | None = None,
        contents: dict[tuple[str, str], str] | None = None,
    ) -> None:
        self.pr = pr or make_pr()
        self.files = [make_file()] if files is None else files
        self.contents = contents or {("app/db.py", HEAD): SOURCE}
        self.posted: list[dict[str, Any]] = []
        self.errors: dict[str, list[Exception]] = {}
        self.calls: list[str] = []

    def _step(self, name: str) -> None:
        self.calls.append(name)
        if queue := self.errors.get(name):
            raise queue.pop(0)

    async def get_pull_request(self, ref: PullRequestRef) -> PRMetadata:
        self._step("get_pull_request")
        return self.pr

    async def list_changed_files(self, ref: PullRequestRef) -> list[ChangedFile]:
        self._step("list_changed_files")
        return self.files

    async def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None:
        self._step("get_file")
        return self.contents.get((path, sha))

    async def existing_feedback(self, ref: PullRequestRef) -> ExistingFeedback:
        self._step("existing_feedback")
        reviews: dict[str, str] = {}
        findings: set[str] = set()
        for number, review in enumerate(self.posted):
            for review_id in find_review_ids(review["body"]):
                reviews[review_id] = f"{PR_URL}#review-{number}"
            for text in [review["body"], *(c["body"] for c in review["comments"])]:
                findings.update(find_finding_ids(text))
        return ExistingFeedback(reviews, frozenset(findings))

    async def create_review(
        self, ref: PullRequestRef, *, commit_sha: str, body: str, comments: list[dict[str, Any]]
    ) -> str:
        self._step("create_review")
        self.posted.append({"commit_sha": commit_sha, "body": body, "comments": comments})
        return f"{PR_URL}#review-{len(self.posted) - 1}"

    async def aclose(self) -> None:
        return None
