"""SQLite repository for review records."""

from __future__ import annotations

from datetime import UTC, datetime

import aiosqlite

from pr_review.domain.models import ReviewRecord, ReviewStatus

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    review_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reviews_status ON reviews (status);
"""


class SqliteReviewRepository:
    def __init__(self, connection: aiosqlite.Connection) -> None:
        self._db = connection

    async def setup(self) -> None:
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()

    async def create(self, record: ReviewRecord) -> bool:
        cursor = await self._db.execute(
            "INSERT OR IGNORE INTO reviews (review_id, status, data) VALUES (?, ?, ?)",
            (record.review_id, record.status.value, record.model_dump_json()),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    async def get(self, review_id: str) -> ReviewRecord | None:
        cursor = await self._db.execute(
            "SELECT data FROM reviews WHERE review_id = ?", (review_id,)
        )
        row = await cursor.fetchone()
        return ReviewRecord.model_validate_json(row[0]) if row else None

    async def save(self, record: ReviewRecord) -> None:
        record.updated_at = datetime.now(UTC)
        await self._db.execute(
            "UPDATE reviews SET status = ?, data = ? WHERE review_id = ?",
            (record.status.value, record.model_dump_json(), record.review_id),
        )
        await self._db.commit()

    async def transition(
        self, review_id: str, expected: set[ReviewStatus], new: ReviewStatus
    ) -> bool:
        marks = ",".join("?" * len(expected))
        cursor = await self._db.execute(
            f"UPDATE reviews SET status = ?, "
            f"data = json_set(data, '$.status', ?, '$.updated_at', ?) "
            f"WHERE review_id = ? AND status IN ({marks})",
            (
                new.value,
                new.value,
                datetime.now(UTC).isoformat(),
                review_id,
                *(s.value for s in expected),
            ),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    async def list_recent(self, owner_id: str | None, limit: int) -> list[ReviewRecord]:
        cursor = await self._db.execute(
            "SELECT data FROM reviews WHERE json_extract(data, '$.owner_id') IS ? "
            "ORDER BY json_extract(data, '$.created_at') DESC LIMIT ?",
            (owner_id, limit),
        )
        return [ReviewRecord.model_validate_json(row[0]) for row in await cursor.fetchall()]

    async def list_by_status(self, statuses: set[ReviewStatus]) -> list[ReviewRecord]:
        marks = ",".join("?" * len(statuses))
        cursor = await self._db.execute(
            f"SELECT data FROM reviews WHERE status IN ({marks})", [s.value for s in statuses]
        )
        return [ReviewRecord.model_validate_json(row[0]) for row in await cursor.fetchall()]
