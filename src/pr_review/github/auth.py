"""GitHub credentials: a static token, or a GitHub App with short-lived installation tokens."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import jwt

from pr_review.config import Settings
from pr_review.domain.errors import GitHubPermanentError
from pr_review.domain.models import PullRequestRef

# (method, path, bearer token) -> decoded JSON
AppRequest = Callable[[str, str, str], Awaitable[dict[str, Any]]]


class GitHubAuth(Protocol):
    async def token(self, ref: PullRequestRef, request: AppRequest) -> str: ...

    async def login(self, ref: PullRequestRef, request: AppRequest) -> str:
        """The account name that comments are posted under."""
        ...


class TokenAuth:
    def __init__(self, token: str) -> None:
        self._token = token
        self._login: str | None = None

    async def token(self, ref: PullRequestRef, request: AppRequest) -> str:
        return self._token

    async def login(self, ref: PullRequestRef, request: AppRequest) -> str:
        if self._login is None:
            self._login = str((await request("GET", "/user", self._token))["login"])
        return self._login


class AnonymousAuth:
    """Read-only access to public repositories, for trying the system out."""

    async def token(self, ref: PullRequestRef, request: AppRequest) -> str:
        return ""

    async def login(self, ref: PullRequestRef, request: AppRequest) -> str:
        raise GitHubPermanentError("Publishing needs GitHub credentials: set GITHUB_TOKEN")


class AppAuth:
    _REFRESH_MARGIN_SECONDS = 300

    def __init__(self, app_id: str, private_key: str, installation_id: int | None = None) -> None:
        self._app_id = app_id
        self._private_key = private_key
        self._installation_id = installation_id
        self._installations: dict[str, int] = {}
        self._tokens: dict[int, tuple[str, float]] = {}
        self._login: str | None = None
        self._lock = asyncio.Lock()

    def _jwt(self) -> str:
        now = int(time.time())
        # Backdated by 60 s to tolerate clock drift, as GitHub recommends.
        claims = {"iat": now - 60, "exp": now + 540, "iss": self._app_id}
        return jwt.encode(claims, self._private_key, algorithm="RS256")

    async def token(self, ref: PullRequestRef, request: AppRequest) -> str:
        async with self._lock:
            installation = self._installation_id or self._installations.get(ref.full_name)
            if installation is None:
                data = await request("GET", f"/repos/{ref.full_name}/installation", self._jwt())
                installation = self._installations[ref.full_name] = int(data["id"])
            cached = self._tokens.get(installation)
            if cached and cached[1] - self._REFRESH_MARGIN_SECONDS > time.time():
                return cached[0]
            data = await request(
                "POST", f"/app/installations/{installation}/access_tokens", self._jwt()
            )
            expires = datetime.fromisoformat(data["expires_at"]).timestamp()
            self._tokens[installation] = (data["token"], expires)
            return str(data["token"])

    async def login(self, ref: PullRequestRef, request: AppRequest) -> str:
        if self._login is None:
            self._login = f"{(await request('GET', '/app', self._jwt()))['slug']}[bot]"
        return self._login


def build_auth(settings: Settings) -> GitHubAuth:
    if settings.github_app_id:
        if settings.github_app_private_key:
            # Env files often carry the PEM on one line with literal \n sequences.
            key = settings.github_app_private_key.get_secret_value().replace("\\n", "\n")
        else:
            assert settings.github_app_private_key_path is not None
            key = settings.github_app_private_key_path.read_text(encoding="utf-8")
        return AppAuth(settings.github_app_id, key, settings.github_app_installation_id)
    if settings.github_token:
        return TokenAuth(settings.github_token.get_secret_value())
    if settings.github_allow_anonymous:
        return AnonymousAuth()
    env_file = Path(".env").absolute()
    looked = "exists, but has no value for it" if env_file.is_file() else "does not exist"
    raise GitHubPermanentError(
        "No GitHub credentials: set GITHUB_TOKEN, or GITHUB_APP_ID with a private key. "
        f"Settings are read from the folder you run the command in: {env_file} {looked}."
    )
