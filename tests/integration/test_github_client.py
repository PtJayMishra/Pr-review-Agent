"""The real GitHub adapter against a mock HTTP transport."""

import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from fakes import REF
from pr_review.domain.errors import (
    GitHubNotFoundError,
    GitHubPermanentError,
    GitHubRateLimitError,
    GitHubTransientError,
    GitHubValidationError,
)
from pr_review.github.auth import AnonymousAuth, AppAuth, TokenAuth, build_auth
from pr_review.github.client import GitHubClient


@pytest.fixture
def client_for(make_settings, monkeypatch):
    waits: list[float] = []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("pr_review.github.client.asyncio.sleep", no_sleep)

    def factory(handler, auth=None, **settings):
        client = GitHubClient(
            make_settings(**settings),
            auth or TokenAuth("tok"),
            transport=httpx.MockTransport(handler),
        )
        client.waits = waits
        return client

    return factory


async def test_files_are_paginated_and_redacted(client_for):
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"

    def handler(request):
        assert request.headers["authorization"] == "Bearer tok"
        page = int(request.url.params["page"])
        link = f'<{request.url.copy_set_param("page", 2)}>; rel="next"' if page == 1 else ""
        item = {
            "filename": f"f{page}.py", "status": "added", "additions": 1, "deletions": 0,
            "patch": f"@@ -0,0 +1 @@\n+k='{secret}'",
        }  # fmt: skip
        return httpx.Response(200, json=[item], headers={"link": link} if link else {})

    files = await client_for(handler).list_changed_files(REF)
    assert [f.path for f in files] == ["f1.py", "f2.py"]
    assert secret not in files[0].patch


async def test_file_paths_are_quoted_and_unusable_files_are_none(client_for):
    seen = []

    def handler(request):
        seen.append(request.url.raw_path.decode())
        if "missing" in request.url.path:
            return httpx.Response(404, json={"message": "Not Found"})
        if "binary" in request.url.path:
            return httpx.Response(200, content=b"\x00\x01")
        return httpx.Response(200, content="héllo".encode())

    client = client_for(handler)
    assert await client.get_file(REF, "src/a b#c?.py", "sha") == "héllo"
    assert await client.get_file(REF, "missing.py", "sha") is None
    assert await client.get_file(REF, "binary.dat", "sha") is None
    assert seen[0] == "/repos/acme/shop/contents/src/a%20b%23c%3F.py?ref=sha"


async def test_server_errors_are_retried_for_reads_only(client_for):
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.method == "GET" and calls.count("GET") == 3:
            return httpx.Response(200, content=b"ok")
        return httpx.Response(502)

    client = client_for(handler)
    assert await client.get_file(REF, "a.py", "sha") == "ok"
    with pytest.raises(GitHubTransientError):
        await client.create_review(REF, commit_sha="s", body="b", comments=[])
    assert calls.count("POST") == 1


async def test_rate_limits(client_for):
    responses = [
        httpx.Response(429, headers={"retry-after": "7"}),
        httpx.Response(
            403,
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 20)},
        ),
        httpx.Response(200, json={"html_url": "u"}),
    ]
    client = client_for(lambda request: responses.pop(0))
    # Safe to repeat even for a write, because GitHub did not process the request.
    assert await client.create_review(REF, commit_sha="s", body="b", comments=[]) == "u"
    assert client.waits[0] == 7
    assert 15 < client.waits[1] <= 22


async def test_long_rate_limit_is_raised_instead_of_waited_out(client_for):
    client = client_for(lambda r: httpx.Response(429, headers={"retry-after": "3000"}))
    with pytest.raises(GitHubRateLimitError):
        await client.get_pull_request(REF)
    assert client.waits == []


async def test_permission_error_is_not_mistaken_for_a_rate_limit(client_for):
    client = client_for(lambda r: httpx.Response(403, json={"message": "Resource not accessible"}))
    with pytest.raises(Exception, match="Resource not accessible"):
        await client.get_pull_request(REF)
    assert client.waits == []


async def test_error_mapping(client_for):
    with pytest.raises(GitHubNotFoundError):
        await client_for(lambda r: httpx.Response(404)).get_pull_request(REF)
    with pytest.raises(GitHubValidationError):
        await client_for(lambda r: httpx.Response(422, json={"message": "bad"})).create_review(
            REF, commit_sha="s", body="b", comments=[]
        )


async def test_review_is_always_a_comment(client_for):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"html_url": "u"})

    await client_for(handler).create_review(REF, commit_sha="s", body="b", comments=[])
    assert sent[0]["event"] == "COMMENT"


async def test_only_own_markers_are_trusted(client_for):
    def handler(request):
        path = request.url.path
        if path == "/user":
            return httpx.Response(200, json={"login": "reviewer"})
        mine, other = {"login": "reviewer"}, {"login": "attacker"}
        if path.endswith("/reviews"):
            body = "<!-- pr-review:review:aa -->"
            return httpx.Response(200, json=[
                {"user": mine, "body": body, "html_url": "mine"},
                {"user": other, "body": body.replace("aa", "bb"), "html_url": "forged"},
            ])  # fmt: skip
        return httpx.Response(200, json=[
            {"user": mine, "body": "<!-- pr-review:finding:01 -->"},
            {"user": other, "body": "<!-- pr-review:finding:02 -->"},
        ])  # fmt: skip

    feedback = await client_for(handler).existing_feedback(REF)
    assert feedback.review_urls == {"aa": "mine"}
    assert feedback.finding_ids == {"01"}


async def test_github_app_token_is_requested_once_and_reused(client_for):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    paths = []

    def handler(request):
        paths.append(request.url.path)
        token = request.headers["authorization"].removeprefix("Bearer ")
        if request.url.path.endswith("/installation"):
            assert jwt.decode(token, key.public_key(), ["RS256"])["iss"] == "42"
            return httpx.Response(200, json={"id": 9})
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "inst", "expires_at": "2099-01-01T00:00:00Z"})
        assert token == "inst"
        return httpx.Response(200, content=b"x")

    client = client_for(handler, auth=AppAuth("42", pem))
    await client.get_file(REF, "a.py", "s")
    await client.get_file(REF, "b.py", "s")
    assert paths.count("/app/installations/9/access_tokens") == 1


async def test_anonymous_access_is_opt_in_and_read_only(client_for, make_settings):
    with pytest.raises(GitHubPermanentError):
        build_auth(make_settings())
    auth = build_auth(make_settings(github_allow_anonymous=True))
    assert isinstance(auth, AnonymousAuth)
    seen = []

    def handler(request):
        seen.append((request.method, "authorization" in request.headers))
        return httpx.Response(200, content=b"x")

    client = client_for(handler, auth=auth)
    assert await client.get_file(REF, "a.py", "s") == "x"
    with pytest.raises(GitHubPermanentError, match="GITHUB_TOKEN"):
        await client.create_review(REF, commit_sha="s", body="b", comments=[])
    assert seen == [("GET", False)]
