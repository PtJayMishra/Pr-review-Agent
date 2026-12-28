import time

import pytest
from fastapi.testclient import TestClient

from fakes import PR_URL, FakeGitHub, FakeLLM, bug_item
from pr_review.api.app import create_app
from pr_review.service import create_service

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def api(make_settings):
    github = FakeGitHub()

    def factory(settings):
        return create_service(settings, github=github, llm=FakeLLM({"bug_agent": [bug_item()]}))

    with TestClient(create_app(make_settings(), factory)) as client:
        client.github = github
        yield client


def wait_for(api, review_id, status):
    deadline = time.time() + 10
    while time.time() < deadline:
        body = api.get(f"/api/reviews/{review_id}", headers=AUTH).json()
        if body["status"] == status:
            return body
        time.sleep(0.02)
    raise AssertionError(body)


def test_review_lifecycle(api):
    response = api.post("/api/reviews", json={"pr_url": PR_URL}, headers=AUTH)
    assert response.status_code == 202
    review_id = response.json()["review_id"]
    body = wait_for(api, review_id, "awaiting_approval")
    assert body["report"]["severity_counts"]["medium"] == 1

    report = api.get(f"/api/reviews/{review_id}/report", headers=AUTH)
    assert report.headers["content-type"].startswith("text/markdown")
    assert "Division by zero" in report.text

    decision = {"approved": True, "reviewer": "lead"}
    url = f"/api/reviews/{review_id}/decision"
    assert api.post(url, json=decision, headers=AUTH).status_code == 202
    wait_for(api, review_id, "published")
    assert api.post(url, json=decision, headers=AUTH).status_code == 409
    assert len(api.github.posted) == 1


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_authentication_is_required(api, headers):
    assert api.post("/api/reviews", json={"pr_url": PR_URL}, headers=headers).status_code == 401
    assert api.get("/api/reviews/x", headers=headers).status_code == 401
    assert api.get("/healthz").status_code == 200


def test_errors(api):
    bad = {"pr_url": "https://evil.test/a/b/pull/1"}
    assert api.post("/api/reviews", json=bad, headers=AUTH).status_code == 422
    assert api.get("/api/reviews/missing", headers=AUTH).status_code == 404
    assert api.post("/api/reviews/missing/resume", headers=AUTH).status_code == 404


def test_server_refuses_to_start_without_a_token(make_settings):
    with pytest.raises(RuntimeError, match="pr-review init"):
        create_app(make_settings(api_auth_token=None))
