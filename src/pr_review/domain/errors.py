"""Error taxonomy.

The split that matters is transient versus permanent. Transient errors are raised so that
LangGraph retries the node and, failing that, leaves a resumable checkpoint. Permanent errors
are routed to the failure node, because running the same thing again cannot help.
"""


class ReviewError(Exception):
    """Base class for every expected failure."""


class TransientError(ReviewError):
    """Retrying later may succeed."""


class PermanentError(ReviewError):
    """Retrying the same operation will fail again."""


class InvalidPullRequestURL(PermanentError):
    pass


class GitHubTransientError(TransientError):
    pass


class GitHubRateLimitError(GitHubTransientError):
    pass


class GitHubPermanentError(PermanentError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GitHubNotFoundError(GitHubPermanentError):
    pass


class GitHubValidationError(GitHubPermanentError):
    """HTTP 422, for example an inline comment on a line outside the diff."""


class StalePullRequestError(PermanentError):
    """The PR changed after it was analysed, so line numbers can no longer be trusted."""


class LLMTransientError(TransientError):
    """Rate limit, overload, timeout or connection failure."""


class LLMOutputError(TransientError):
    """The model answered, but not with usable structured output."""


class LLMOutputTruncatedError(LLMOutputError):
    """The output token limit was reached. A smaller batch may fit."""


class LLMPermanentError(PermanentError):
    """Authentication, configuration or invalid request."""


class LLMRefusalError(LLMPermanentError):
    """The provider's safety system declined the request."""


class ReviewNotFoundError(ReviewError):
    pass


class ReviewConflictError(ReviewError):
    """The requested action does not fit the review's current status."""
