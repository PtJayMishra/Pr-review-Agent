"""Chooses the GitHub token of the user a review belongs to."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from pr_review.accounts.service import AccountService
from pr_review.domain.errors import GitHubPermanentError
from pr_review.domain.models import PullRequestRef
from pr_review.github.auth import AppRequest, GitHubAuth

# Tasks inherit it, so the parallel workflow nodes of one review all see the same owner. This
# keeps user ids and tokens out of the workflow state and its checkpoints.
_owner: ContextVar[str | None] = ContextVar("review_owner", default=None)


@contextmanager
def acting_as(owner_id: str | None) -> Iterator[None]:
    reset = _owner.set(owner_id)
    try:
        yield
    finally:
        _owner.reset(reset)


class PerUserAuth:
    def __init__(self, accounts: AccountService, server: GitHubAuth | None) -> None:
        self._accounts = accounts
        self._server = server

    async def token(self, ref: PullRequestRef, request: AppRequest) -> str:
        if owner := _owner.get():
            return (await self._reveal(owner))[0]
        return await self._server_auth().token(ref, request)

    async def login(self, ref: PullRequestRef, request: AppRequest) -> str:
        if owner := _owner.get():
            return (await self._reveal(owner))[1]
        return await self._server_auth().login(ref, request)

    async def _reveal(self, owner: str) -> tuple[str, str]:
        # A web user never falls back to the server's own token: that would give every account
        # access to whatever the operator can see.
        if stored := await self._accounts.reveal_token(owner):
            return stored
        raise GitHubPermanentError("Add your GitHub token in Settings first.", 401)

    def _server_auth(self) -> GitHubAuth:
        if self._server is None:
            raise GitHubPermanentError("The server has no GitHub credentials of its own")
        return self._server
