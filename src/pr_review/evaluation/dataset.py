"""Labelled evaluation cases.

A case holds the full before and after text of each file. The patch is derived from them, and
labels point at code through an anchor string, so nobody has to count line numbers by hand.
"""

from __future__ import annotations

import difflib
import tomllib
from importlib.resources import files
from typing import Any

from pydantic import BaseModel, Field

from pr_review.domain.models import (
    AgentName,
    ChangedFile,
    PRMetadata,
    PullRequestRef,
    RepositoryInfo,
)
from pr_review.domain.redaction import redact
from pr_review.ports import ExistingFeedback


class CaseFile(BaseModel):
    path: str
    before: str = ""
    after: str

    def patch(self) -> str:
        diff = difflib.unified_diff(
            self.before.splitlines(), self.after.splitlines(), lineterm="", n=3
        )
        return "\n".join(list(diff)[2:])  # GitHub leaves out the ---/+++ header


class Expected(BaseModel):
    agent: AgentName
    categories: list[str]
    path: str
    anchor: str = Field(description="Text that occurs on exactly one line of the new file")
    issue: str = Field(description="What a correct finding says; used by the LLM judge")


class Case(BaseModel):
    id: str
    title: str
    body: str = ""
    language: str = "Python"
    guidelines: str | None = None
    files: list[CaseFile]
    expected: list[Expected] = []

    def line_of(self, expected: Expected) -> int:
        text = next(f.after for f in self.files if f.path == expected.path)
        lines = [n for n, line in enumerate(text.splitlines(), 1) if expected.anchor in line]
        if len(lines) != 1:
            raise ValueError(f"{self.id}: anchor {expected.anchor!r} matches {len(lines)} lines")
        return lines[0]


def load_cases(only: list[str] | None = None) -> list[Case]:
    folder = files("pr_review.evaluation") / "cases"
    cases = [
        Case.model_validate(tomllib.loads(item.read_text(encoding="utf-8")))
        for item in sorted(folder.iterdir(), key=lambda i: i.name)
        if item.name.endswith(".toml")
    ]
    if only:
        if unknown := set(only) - {case.id for case in cases}:
            raise ValueError(f"Unknown case ids: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.id in only]
    return cases


class CaseGateway:
    """Serves a case through the GitHubGateway interface, so the real workflow can run on it."""

    HEAD, BASE = "head", "base"
    GUIDELINES_PATH = "CONTRIBUTING.md"

    def __init__(self, case: Case) -> None:
        self._case = case
        self.ref = PullRequestRef(owner="eval", repo=case.id, number=1)

    async def get_pull_request(self, ref: PullRequestRef) -> PRMetadata:
        changed = self._changed()
        return PRMetadata(
            ref=ref,
            title=self._case.title,
            body=self._case.body,
            author="eval",
            state="open",
            draft=False,
            base_ref="main",
            base_sha=self.BASE,
            head_ref="feature",
            head_sha=self.HEAD,
            changed_files=len(changed),
            additions=sum(f.additions for f in changed),
            deletions=sum(f.deletions for f in changed),
            html_url="https://example.invalid/eval",
            repository=RepositoryInfo(
                full_name=ref.full_name,
                private=True,
                default_branch="main",
                language=self._case.language,
            ),
        )

    async def list_changed_files(self, ref: PullRequestRef) -> list[ChangedFile]:
        return self._changed()

    def _changed(self) -> list[ChangedFile]:
        result = []
        for file in self._case.files:
            patch = file.patch()
            lines = patch.split("\n")
            result.append(
                ChangedFile(
                    path=file.path,
                    status="modified" if file.before else "added",
                    additions=sum(line.startswith("+") for line in lines),
                    deletions=sum(line.startswith("-") for line in lines),
                    patch=redact(patch),
                )
            )
        return result

    async def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None:
        if sha == self.BASE:
            return self._case.guidelines if path == self.GUIDELINES_PATH else None
        return next((redact(f.after) for f in self._case.files if f.path == path), None)

    async def existing_feedback(self, ref: PullRequestRef) -> ExistingFeedback:
        return ExistingFeedback({}, frozenset())

    async def create_review(
        self, ref: PullRequestRef, *, commit_sha: str, body: str, comments: list[dict[str, Any]]
    ) -> str:
        raise AssertionError("evaluation never publishes")

    async def aclose(self) -> None:
        return None
