"""Environment-based configuration. Secrets use SecretStr so they never appear in logs."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    # LLM
    llm_provider: Literal["anthropic", "langchain"] = "anthropic"
    # For "langchain", use init_chat_model's "provider:model" form, e.g. "google_genai:<model>"
    llm_model: str = "claude-opus-5-6"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = Field(default=32_000, ge=1_000)
    llm_timeout_seconds: float = Field(default=300, gt=0)
    llm_max_retries: int = Field(default=3, ge=0)
    llm_max_concurrency: int = Field(default=6, ge=1)
    # Paces requests for providers with a per-minute quota, such as free tiers. 0 means no limit.
    llm_requests_per_minute: int = Field(default=0, ge=0)
    llm_refusal_fallbacks: bool = True
    llm_api_key: SecretStr | None = None  # key for the "langchain" provider
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str | None = None

    # GitHub: a token, or a GitHub App
    github_token: SecretStr | None = None
    github_app_id: str | None = None
    github_app_private_key: SecretStr | None = None
    github_app_private_key_path: Path | None = None
    github_app_installation_id: int | None = None
    # Without credentials, read public PRs anonymously (60 requests per hour, no publishing)
    github_allow_anonymous: bool = False
    github_api_url: str = "https://api.github.com"
    github_web_host: str = "github.com"
    github_timeout_seconds: float = Field(default=30, gt=0)
    github_max_retries: int = Field(default=3, ge=0)
    github_max_rate_limit_wait_seconds: float = Field(default=60, ge=0)
    github_max_concurrency: int = Field(default=8, ge=1)

    # Review behaviour
    review_require_approval: bool = True
    review_min_confidence: float = Field(default=0.5, ge=0, le=1)
    review_max_batch_chars: int = Field(default=60_000, ge=2_000)
    review_max_batches: int = Field(default=40, ge=1)
    review_context_lines: int = Field(default=30, ge=0)
    review_max_inline_comments: int = Field(default=50, ge=0)
    review_max_agent_attempts: int = Field(default=3, ge=1)
    review_retry_backoff_seconds: float = Field(default=5, ge=0)
    review_guideline_paths: list[str] = [
        ".github/pr-review-guidelines.md",
        "CONTRIBUTING.md",
        ".github/CONTRIBUTING.md",
    ]
    review_ignore_globs: list[str] = []

    # Persistence
    data_dir: Path = Path("data")

    # API
    api_auth_token: SecretStr | None = None
    api_allow_unauthenticated: bool = False
    # Encrypts users' GitHub tokens. Setting it turns on accounts and the web interface.
    # Create it with "pr-review init"; if it changes, users must enter their tokens again.
    vault_key: SecretStr | None = None
    accounts_allow_signup: bool = True
    frontend_dir: Path = Path("frontend/dist")
    api_max_concurrent_reviews: int = Field(default=4, ge=1)

    # LangSmith
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_endpoint: str | None = None
    langsmith_project: str = "pr-review"
    langsmith_hide_content: bool = False

    log_level: str = "INFO"
    log_json: bool = True

    @field_validator("github_api_url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("GITHUB_API_URL must use https, because credentials are sent to it")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.llm_provider == "langchain" and ":" not in self.llm_model:
            raise ValueError(
                'LLM_PROVIDER=langchain needs LLM_MODEL as "provider:model", '
                'for example "google_genai:<model>"'
            )
        if self.langsmith_tracing and self.langsmith_api_key is None:
            raise ValueError("LANGSMITH_TRACING=true needs LANGSMITH_API_KEY")
        if self.github_app_id and not (
            self.github_app_private_key or self.github_app_private_key_path
        ):
            raise ValueError(
                "GITHUB_APP_ID needs GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH"
            )
        return self
