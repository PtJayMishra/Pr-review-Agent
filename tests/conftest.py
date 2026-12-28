from pathlib import Path
from typing import Any

import pytest

from pr_review.config import Settings


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests must not pick up the developer's credentials or send traces."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


@pytest.fixture
def make_settings(tmp_path: Path):
    def factory(**overrides: Any) -> Settings:
        values = {
            "data_dir": tmp_path / "data",
            "review_retry_backoff_seconds": 0,
            "api_auth_token": "test-token",
        }
        return Settings(_env_file=None, **(values | overrides))

    return factory
