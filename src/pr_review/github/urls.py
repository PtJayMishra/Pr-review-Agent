"""Pull request URL parsing. Only the configured host is accepted."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from pr_review.domain.errors import InvalidPullRequestURL
from pr_review.domain.models import PullRequestRef

_PATH = re.compile(
    r"^/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})/(?P<repo>[A-Za-z0-9._-]{1,100})"
    r"/pull/(?P<number>[1-9]\d{0,9})(?:/.*)?$"
)


def parse_pull_request_url(url: str, host: str = "github.com") -> PullRequestRef:
    try:
        parts = urlsplit(url.strip())
        actual_host = parts.hostname
    except ValueError as exc:
        raise InvalidPullRequestURL("Not a valid URL") from exc
    match = _PATH.match(parts.path)
    if (
        parts.scheme != "https"
        or actual_host not in {host, f"www.{host}"}
        or match is None
        or match["repo"] in {".", ".."}
    ):
        raise InvalidPullRequestURL(
            f"Expected a pull request URL like https://{host}/owner/repo/pull/123"
        )
    return PullRequestRef(owner=match["owner"], repo=match["repo"], number=int(match["number"]))
