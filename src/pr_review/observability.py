"""Structured logging and LangSmith tracing."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

import langsmith
from langsmith.run_helpers import tracing_context

from pr_review.config import Settings
from pr_review.domain.models import ReviewRecord

logger = logging.getLogger(__name__)
review_id_var: ContextVar[str | None] = ContextVar("review_id", default=None)
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class _Formatter(logging.Formatter):
    def __init__(self, as_json: bool) -> None:
        super().__init__()
        self._as_json = as_json

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if review_id := review_id_var.get():
            entry["review_id"] = review_id
        entry |= {k: v for k, v in vars(record).items() if k not in _STANDARD}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        if self._as_json:
            return json.dumps(entry, default=str)
        head = f"{entry.pop('time')} {entry.pop('level')} {entry.pop('message')}"
        return " ".join([head, *(f"{k}={v}" for k, v in entry.items())])


def configure_logging(settings: Settings) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_Formatter(settings.log_json))
    logging.basicConfig(level=settings.log_level.upper(), handlers=[handler], force=True)
    for noisy in ("httpx", "httpx2", "httpcore", "aiosqlite"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class Tracing:
    """Tracing is scoped to a review through a context, not switched on through os.environ."""

    def __init__(self, settings: Settings) -> None:
        self._project = settings.langsmith_project
        self.client: langsmith.Client | None = None
        if settings.langsmith_tracing and settings.langsmith_api_key:
            hide = settings.langsmith_hide_content or None
            self.client = langsmith.Client(
                api_url=settings.langsmith_endpoint,
                api_key=settings.langsmith_api_key.get_secret_value(),
                hide_inputs=hide,
                hide_outputs=_usage_only if hide else None,
            )

    @contextmanager
    def activate(self, review_id: str) -> Iterator[None]:
        token = review_id_var.set(review_id)
        try:
            with tracing_context(
                enabled=self.client is not None, client=self.client, project_name=self._project
            ):
                yield
        finally:
            review_id_var.reset(token)

    def record_decision(self, record: ReviewRecord) -> None:
        """Send the human verdict to LangSmith: a direct signal of output quality."""
        if self.client is None or record.report is None or record.decision is None:
            return
        total = record.report.total
        if not record.decision.approved:
            accepted = 0
        elif record.decision.finding_ids is None:
            accepted = total
        else:
            accepted = len(set(record.decision.finding_ids))
        try:
            self.client.create_feedback(
                record.trace_id,
                key="findings_accepted",
                score=accepted / total if total else float(record.decision.approved),
                comment=record.decision.note,
            )
        except Exception:  # monitoring must never break a review
            logger.warning("could not send LangSmith feedback", exc_info=True)

    def flush(self) -> None:
        if self.client is not None:
            self.client.flush()


def _usage_only(outputs: dict[str, object]) -> dict[str, object]:
    """Hide content but keep token counts."""
    return {k: v for k, v in outputs.items() if k == "usage_metadata"}
