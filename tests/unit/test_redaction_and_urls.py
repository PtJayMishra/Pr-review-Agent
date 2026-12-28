import pytest

from pr_review.config import Settings
from pr_review.domain.errors import InvalidPullRequestURL
from pr_review.domain.redaction import redact
from pr_review.github.urls import parse_pull_request_url


@pytest.mark.parametrize(
    ("secret", "kind"),
    [
        ("AKIA" + "ABCDEFGHIJKLMNOP", "aws-access-key"),
        ("ghp_" + "a1B2" * 9, "github-token"),
        ("sk-ant-" + "api03-" + "x" * 30, "anthropic-key"),
        ("xoxb-" + "1234567890-abc", "slack-token"),
    ],
)
def test_known_tokens_are_masked(secret, kind):
    result = redact(f'+KEY = "{secret}"')
    assert secret not in result
    assert result == f'+KEY = "[REDACTED:{kind}]"'


def test_url_password_is_masked_but_templates_are_kept():
    assert redact("postgres://app:hunter22@db/x") == "postgres://app:[REDACTED:password]@db/x"
    assert redact("postgres://app:${PASS}@db/x") == "postgres://app:${PASS}@db/x"


def test_private_key_block_keeps_line_count_and_diff_markers():
    body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
    patch = "\n".join(
        [
            "+-----BEGIN PRIVATE KEY-----", f"+{body}", f"+{body}", "+-----END PRIVATE KEY-----",
            "+after = 1",
        ]
    )  # fmt: skip
    result = redact(patch)
    assert body not in result
    assert result.count("\n") == patch.count("\n")
    assert all(line.startswith("+") for line in result.split("\n"))
    assert result.endswith("+after = 1")


def test_unterminated_key_does_not_swallow_code():
    code = "-----BEGIN PRIVATE KEY-----\ndef handler(event):\n    return 1"
    assert redact(code) == code


def test_ordinary_code_is_untouched():
    code = "def skip(a):\n    return task-force_mode + 'https://x.test/a:b@c'"
    assert redact(code) == code


def test_url_parsing():
    ref = parse_pull_request_url("https://github.com/acme/shop.js/pull/12/files?w=1#diff")
    assert (ref.owner, ref.repo, ref.number) == ("acme", "shop.js", 12)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b/pull/1",
        "https://evil.test/a/b/pull/1",
        "https://github.com.evil.test/a/b/pull/1",
        "https://github.com@evil.test/a/b/pull/1",
        "https://github.com/a/../pull/1",
        "https://github.com/a/b/issues/1",
        "https://github.com/a/b/pull/0",
        "https://[bad/a/b/pull/1",
        "",
    ],
)
def test_bad_urls_are_rejected(url):
    with pytest.raises(InvalidPullRequestURL):
        parse_pull_request_url(url)


def test_settings_reject_unsafe_or_incomplete_configuration():
    for values in (
        {"github_api_url": "http://api.github.com"},
        {"langsmith_tracing": True},
        {"github_app_id": "1"},
    ):
        with pytest.raises(ValueError):
            Settings(_env_file=None, **values)


def test_secrets_do_not_show_in_repr():
    assert "s3cret" not in repr(Settings(_env_file=None, github_token="s3cret"))
