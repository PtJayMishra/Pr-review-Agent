"""Accounts, sessions, the token vault, and isolation between users."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from fakes import PR_URL, FakeLLM, bug_item, make_file
from pr_review.accounts.crypto import VaultCipher, new_vault_key
from pr_review.api.app import create_app
from pr_review.github.client import GitHubClient
from pr_review.service import create_service

TOKENS = {"github_pat_alice_000000001111": "alice", "github_pat_bobby_000000002222": "bob"}
ALICE, BOB = TOKENS
PASSWORD = "correct horse battery"
CSRF = {"X-Requested-With": "pr-review"}


class Hub:
    """GitHub over HTTP. Records which token each request used."""

    def __init__(self):
        self.used: list[str] = []
        self.posted: list[dict] = []

    def __call__(self, request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        self.used.append(token)
        path = request.url.path
        if token not in TOKENS:
            return httpx.Response(401, json={"message": "Bad credentials"})
        if path == "/user":
            return httpx.Response(200, json={"login": TOKENS[token]})
        if path.endswith("/pulls/7"):
            repo = {"full_name": "acme/shop", "private": True, "default_branch": "main"}
            return httpx.Response(200, json={
                "title": "Add lookup", "body": None, "user": None, "state": "open",
                "changed_files": 1, "additions": 1, "deletions": 0, "html_url": PR_URL,
                "base": {"ref": "main", "sha": "b" * 40, "repo": repo},
                "head": {"ref": "f", "sha": "a" * 40},
            })  # fmt: skip
        if path.endswith("/files"):
            file = make_file()
            return httpx.Response(200, json=[{
                "filename": file.path, "status": "added", "additions": 1, "deletions": 0,
                "patch": file.patch,
            }])  # fmt: skip
        if request.method == "POST":
            self.posted.append(json.loads(request.content))
            return httpx.Response(200, json={"html_url": "https://github.com/r"})
        if "/contents/" in path:
            return httpx.Response(404, json={})
        return httpx.Response(200, json=[])


@pytest.fixture
def web(make_settings, monkeypatch):
    hub = Hub()
    transport = httpx.MockTransport(hub)
    settings = make_settings(vault_key=new_vault_key(), api_auth_token=None)
    monkeypatch.setattr(
        "pr_review.service.GitHubClient",
        lambda s, auth: GitHubClient(s, auth, transport=transport),
    )
    llm = FakeLLM({"bug_agent": [bug_item()]})
    app = create_app(settings, lambda s: create_service(s, llm=llm), transport)
    with TestClient(app, headers=CSRF) as client:
        client.hub, client.settings = hub, settings
        yield client


def sign_up(web, email="alice@example.com"):
    web.cookies.clear()
    response = web.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response


def wait_for(web, review_id, status):
    deadline = time.time() + 10
    while time.time() < deadline:
        body = web.get(f"/api/reviews/{review_id}").json()
        if body["status"] == status:
            return body
        time.sleep(0.02)
    raise AssertionError(body)


def test_full_journey_uses_only_the_users_own_token(web):
    sign_up(web)
    assert web.post("/api/reviews", json={"pr_url": PR_URL}).status_code == 502  # no token yet
    saved = web.put("/api/vault/github", json={"token": ALICE})
    assert saved.json()["login"] == "alice"
    assert saved.json()["last4"] == "1111"
    assert ALICE not in saved.text + web.get("/api/auth/me").text

    review_id = web.post("/api/reviews", json={"pr_url": PR_URL}).json()["review_id"]
    body = wait_for(web, review_id, "awaiting_approval")
    finding = body["report"]["findings"][0]["id"]
    decision = {"approved": True, "finding_ids": [finding], "reviewer": "someone else"}
    web.post(f"/api/reviews/{review_id}/decision", json=decision)
    body = wait_for(web, review_id, "published")
    assert body["decision"]["reviewer"] == "alice@example.com"
    assert len(web.hub.posted) == 1
    assert set(web.hub.used) == {ALICE}
    assert web.get("/api/reviews").json()[0]["pr_title"] == "Add lookup"


def test_users_cannot_see_or_decide_each_others_reviews(web):
    sign_up(web)
    web.put("/api/vault/github", json={"token": ALICE})
    review_id = web.post("/api/reviews", json={"pr_url": PR_URL}).json()["review_id"]
    wait_for(web, review_id, "awaiting_approval")

    sign_up(web, "bob@example.com")
    assert web.get("/api/reviews").json() == []
    url = f"/api/reviews/{review_id}"
    assert web.get(url).status_code == 404
    assert web.get(f"{url}/report").status_code == 404
    assert web.post(f"{url}/decision", json={"approved": True}).status_code == 404
    assert web.post(f"{url}/resume").status_code == 404
    assert web.get("/api/auth/me").json()["github"] is None

    web.put("/api/vault/github", json={"token": BOB})
    own = web.post("/api/reviews", json={"pr_url": PR_URL}).json()["review_id"]
    assert own != review_id
    wait_for(web, own, "awaiting_approval")


def test_token_and_password_are_not_readable_on_disk(web):
    sign_up(web)
    web.put("/api/vault/github", json={"token": ALICE})
    session = web.cookies["pr_review_session"]
    raw = b"".join(p.read_bytes() for p in web.settings.data_dir.iterdir())
    assert b"alice@example.com" in raw  # the check does look at the right files
    for secret in (ALICE, PASSWORD, session):
        assert secret.encode() not in raw


def test_bad_tokens_are_not_saved(web):
    sign_up(web)
    for token in ("short", "ghp_" + "x" * 36, "has spaces in it, clearly wrong"):
        response = web.put("/api/vault/github", json={"token": token})
        assert response.status_code == 422
        assert token not in response.text
    assert web.get("/api/auth/me").json()["github"] is None


def test_token_can_be_deleted(web):
    sign_up(web)
    web.put("/api/vault/github", json={"token": ALICE})
    assert web.delete("/api/vault/github").status_code == 204
    assert web.get("/api/auth/me").json()["github"] is None


def test_session_cookie_is_protected_and_logout_ends_it(web):
    cookie = sign_up(web).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    session = web.cookies["pr_review_session"]
    assert web.get("/api/auth/me").status_code == 200
    web.post("/api/auth/logout")
    web.cookies.set("pr_review_session", session)  # a stolen copy is useless afterwards
    assert web.get("/api/auth/me").status_code == 401


def test_cross_site_requests_are_refused(web):
    sign_up(web)
    del web.headers["X-Requested-With"]
    assert web.post("/api/reviews", json={"pr_url": PR_URL}).status_code == 403
    assert web.delete("/api/vault/github").status_code == 403
    assert web.post("/api/auth/logout").status_code == 403


def test_login_errors_do_not_reveal_accounts_and_are_throttled(web):
    sign_up(web)
    web.cookies.clear()

    def attempt(email, password="wrong password"):
        return web.post("/api/auth/login", json={"email": email, "password": password})

    unknown, wrong = attempt("nobody@example.com"), attempt("alice@example.com")
    assert (unknown.status_code, unknown.text) == (wrong.status_code, wrong.text)
    assert attempt("Alice@Example.com ", PASSWORD).status_code == 200
    for _ in range(5):
        attempt("alice@example.com")
    assert attempt("alice@example.com", PASSWORD).status_code == 429


@pytest.mark.parametrize(
    ("email", "password", "code"),
    [
        ("not-an-email", PASSWORD, 422),
        ("a@example.com", "short", 422),
        ("alice@example.com", PASSWORD, 409),
        ("a@example.com", "x" * 300, 422),
    ],
)
def test_sign_up_validation(web, email, password, code):
    sign_up(web)
    response = web.post("/api/auth/signup", json={"email": email, "password": password})
    assert response.status_code == code
    assert password not in response.text


def test_security_headers(web):
    headers = web.get("/api/auth/config").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"


def test_vault_binds_tokens_to_user_and_key():
    key = new_vault_key()
    blob = VaultCipher(key).encrypt("secret", owner="u1")
    assert VaultCipher(key).decrypt(blob, owner="u1") == "secret"
    assert VaultCipher(key).decrypt(blob, owner="u2") is None
    assert VaultCipher(new_vault_key()).decrypt(blob, owner="u1") is None
    with pytest.raises(RuntimeError, match="pr-review init"):
        VaultCipher("nonsense")


def test_web_interface_is_served_for_page_addresses(make_settings, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>app</title>")
    (dist / "assets" / "a.js").write_text("1")
    (tmp_path / "secret.txt").write_text("secret")
    settings = make_settings(vault_key=new_vault_key(), frontend_dir=dist)
    with TestClient(create_app(settings, lambda s: create_service(s, llm=FakeLLM()))) as client:
        assert "<title>app" in client.get("/reviews/abc").text
        assert client.get("/assets/a.js").text == "1"
        assert client.get("/api/nope").status_code == 404
        assert "secret" not in client.get("/assets/..%2f..%2fsecret.txt").text
