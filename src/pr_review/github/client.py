"""GitHub REST adapter with pagination, rate-limit handling and retries."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any
from urllib.parse import quote

import httpx
import langsmith

from pr_review.config import Settings
from pr_review.domain.errors import (
    GitHubNotFoundError,
    GitHubPermanentError,
    GitHubRateLimitError,
    GitHubTransientError,
    GitHubValidationError,
)
from pr_review.domain.models import ChangedFile, PRMetadata, PullRequestRef, RepositoryInfo
from pr_review.domain.redaction import redact
from pr_review.github.auth import GitHubAuth
from pr_review.github.markers import find_finding_ids, find_review_ids
from pr_review.ports import ExistingFeedback

logger = logging.getLogger(__name__)

_JSON = "application/vnd.github+json"
_RAW = "application/vnd.github.raw+json"
_MAX_FILE_BYTES = 1_000_000


class GitHubClient:
    def __init__(
        self,
        settings: Settings,
        auth: GitHubAuth,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._auth = auth
        self._max_retries = settings.github_max_retries
        self._max_wait = settings.github_max_rate_limit_wait_seconds
        self._slots = asyncio.Semaphore(settings.github_max_concurrency)
        self._http = httpx.AsyncClient(
            base_url=settings.github_api_url,
            timeout=settings.github_timeout_seconds,
            transport=transport,
            headers={"X-GitHub-Api-Version": "2022-11-28", "User-Agent": "pr-review"},
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- reading ---------------------------------------------------------------------------

    async def get_pull_request(self, ref: PullRequestRef) -> PRMetadata:
        data = (await self._call(ref, "GET", f"/repos/{ref.full_name}/pulls/{ref.number}")).json()
        repo = data["base"]["repo"]
        return PRMetadata(
            ref=ref,
            title=redact(data["title"]),
            body=redact(data["body"] or ""),
            author=(data["user"] or {}).get("login", "ghost"),
            state=data["state"],
            draft=bool(data.get("draft")),
            base_ref=data["base"]["ref"],
            base_sha=data["base"]["sha"],
            head_ref=data["head"]["ref"],
            head_sha=data["head"]["sha"],
            changed_files=data["changed_files"],
            additions=data["additions"],
            deletions=data["deletions"],
            html_url=data["html_url"],
            repository=RepositoryInfo(
                full_name=repo["full_name"],
                private=repo["private"],
                default_branch=repo["default_branch"],
                language=repo.get("language"),
            ),
        )

    async def list_changed_files(self, ref: PullRequestRef) -> list[ChangedFile]:
        items = await self._paginate(ref, f"/repos/{ref.full_name}/pulls/{ref.number}/files")
        return [
            ChangedFile(
                path=item["filename"],
                status=item["status"],
                additions=item["additions"],
                deletions=item["deletions"],
                patch=redact(item["patch"]) if item.get("patch") else None,
                previous_path=item.get("previous_filename"),
            )
            for item in items
        ]

    async def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None:
        """Return the file's text, or None if it is missing, too large or not UTF-8 text."""
        url = f"/repos/{ref.full_name}/contents/{quote(path, safe='/')}"
        try:
            response = await self._call(ref, "GET", url, params={"ref": sha}, accept=_RAW)
        except GitHubNotFoundError:
            return None
        raw = response.content
        if len(raw) > _MAX_FILE_BYTES or b"\0" in raw:
            return None
        try:
            return redact(raw.decode("utf-8"))
        except UnicodeDecodeError:
            return None

    async def existing_feedback(self, ref: PullRequestRef) -> ExistingFeedback:
        base = f"/repos/{ref.full_name}/pulls/{ref.number}"
        reviews, comments, login = await asyncio.gather(
            self._paginate(ref, f"{base}/reviews"),
            self._paginate(ref, f"{base}/comments"),
            self._login(ref),
        )

        def own(item: dict[str, Any]) -> bool:
            # Anyone can type a marker into a comment. Honour only the ones we wrote, or a PR
            # author could suppress findings.
            user = item.get("user") or {}
            return user.get("login") == login if login else user.get("type") == "Bot"

        review_urls: dict[str, str] = {}
        findings: set[str] = set()
        for review in filter(own, reviews):
            body = review.get("body") or ""
            findings.update(find_finding_ids(body))
            for review_id in find_review_ids(body):
                review_urls[review_id] = review["html_url"]
        for comment in filter(own, comments):
            findings.update(find_finding_ids(comment.get("body") or ""))
        return ExistingFeedback(review_urls=review_urls, finding_ids=frozenset(findings))

    async def _login(self, ref: PullRequestRef) -> str | None:
        try:
            return await self._auth.login(ref, self._app_request)
        except GitHubPermanentError:
            # GitHub Actions tokens may not read /user.
            logger.info("could not resolve own login; matching on bot accounts instead")
            return None

    # -- writing ---------------------------------------------------------------------------

    async def create_review(
        self, ref: PullRequestRef, *, commit_sha: str, body: str, comments: list[dict[str, Any]]
    ) -> str:
        # The event is fixed on purpose: this system must never approve or block a PR.
        payload = {"commit_id": commit_sha, "event": "COMMENT", "body": body, "comments": comments}
        response = await self._call(
            ref, "POST", f"/repos/{ref.full_name}/pulls/{ref.number}/reviews", json=payload
        )
        return str(response.json()["html_url"])

    # -- transport -------------------------------------------------------------------------

    async def _paginate(self, ref: PullRequestRef, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            response = await self._call(ref, "GET", path, params={"per_page": 100, "page": page})
            items.extend(response.json())
            if "next" not in response.links:
                return items
            page += 1

    async def _call(
        self,
        ref: PullRequestRef,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        accept: str = _JSON,
    ) -> httpx.Response:
        with langsmith.trace(
            "github_request", run_type="tool", inputs={"method": method, "path": path}
        ) as run:
            token = await self._auth.token(ref, self._app_request)
            response = await self._send(
                method, path, token=token, params=params, json=json, accept=accept
            )
            run.end(outputs={"status": response.status_code})
            return response

    async def _app_request(self, method: str, path: str, token: str) -> dict[str, Any]:
        data: dict[str, Any] = (await self._send(method, path, token=token)).json()
        return data

    async def _send(
        self,
        method: str,
        path: str,
        *,
        token: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
        accept: str = _JSON,
    ) -> httpx.Response:
        headers = {"Accept": accept}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif method != "GET":
            raise GitHubPermanentError("Publishing needs GitHub credentials: set GITHUB_TOKEN")
        # A write that timed out may have been applied, so only the publisher, which can check
        # for its marker first, may repeat it. Rate-limited requests were never processed.
        idempotent = method == "GET"
        attempt = 0
        while True:
            error: GitHubTransientError
            wait = min(2**attempt, 20) + random.uniform(0, 0.5)  # noqa: S311
            try:
                async with self._slots:
                    response = await self._http.request(
                        method, path, headers=headers, params=params, json=json
                    )
            except httpx.TransportError as exc:
                error = GitHubTransientError(f"{method} {path}: {type(exc).__name__}")
                can_retry = idempotent
            else:
                if response.is_success:
                    return response
                limit_wait = _rate_limit_wait(response)
                if limit_wait is not None:
                    wait = limit_wait
                    error = GitHubRateLimitError(f"GitHub rate limit reached; retry in {wait:.0f}s")
                    can_retry = wait <= self._max_wait
                elif response.status_code >= 500:
                    error = GitHubTransientError(f"{method} {path}: HTTP {response.status_code}")
                    can_retry = idempotent
                else:
                    raise _permanent_error(method, path, response)
            if not can_retry or attempt >= self._max_retries:
                raise error
            attempt += 1
            logger.warning(
                "github request retry",
                extra={"error": str(error), "attempt": attempt, "wait_seconds": round(wait, 1)},
            )
            await asyncio.sleep(wait)


def _rate_limit_wait(response: httpx.Response) -> float | None:
    """Seconds to wait if the response is a primary or secondary rate limit, else None."""
    if response.status_code not in {403, 429}:
        return None
    if (retry_after := response.headers.get("retry-after", "")).isdigit():
        return float(retry_after)
    if response.headers.get("x-ratelimit-remaining") == "0":
        reset = response.headers.get("x-ratelimit-reset", "")
        return max(float(reset) - time.time(), 0) + 1 if reset.isdigit() else 60.0
    if response.status_code == 429 or "secondary rate limit" in response.text.lower():
        return 60.0
    return None


def _permanent_error(method: str, path: str, response: httpx.Response) -> GitHubPermanentError:
    try:
        body = response.json()
        detail = f"{body.get('message', '')} {body.get('errors') or ''}".strip()
    except (ValueError, AttributeError):
        detail = ""
    hint = {
        401: "GitHub rejected the token. It may be expired or revoked. ",
        403: "The GitHub token lacks a permission. It needs Contents: read and "
        "Pull requests: read and write on this repository. ",
        404: "Not found. The link may be wrong, or the token has no access to it. ",
    }.get(response.status_code, "")
    message = f"{hint}({method} {path}: HTTP {response.status_code} {detail})"[:500]
    if response.status_code == 404:
        return GitHubNotFoundError(message, 404)
    if response.status_code == 422:
        return GitHubValidationError(message, 422)
    return GitHubPermanentError(message, response.status_code)
