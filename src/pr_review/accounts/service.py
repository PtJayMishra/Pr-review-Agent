"""User accounts, sessions and the GitHub token vault."""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel

from pr_review.accounts.crypto import VaultCipher, hash_password, verify_password
from pr_review.domain.errors import ReviewError

SESSION_SECONDS = 7 * 24 * 3600
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS github_tokens (
    user_id TEXT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    ciphertext BLOB NOT NULL,
    login TEXT NOT NULL,
    last4 TEXT NOT NULL,
    expires_at TEXT,
    updated_at TEXT NOT NULL
);
"""


class AccountError(ReviewError):
    """Invalid sign-up data or wrong credentials. The message is safe to show."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


class User(BaseModel):
    id: str
    email: str


class StoredToken(BaseModel):
    """What may leave the server about a saved token. Never the token itself."""

    login: str
    last4: str
    expires_at: str | None
    updated_at: str


class Throttle:
    """Counts failures per key in a sliding window. Kept in memory, so per process."""

    def __init__(self, limit: int, window_seconds: float) -> None:
        self._limit = limit
        self._window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        events = self._events.get(key)
        if events is None:
            return
        cutoff = time.monotonic() - self._window
        while events and events[0] < cutoff:
            events.popleft()
        if not events:
            del self._events[key]
        elif len(events) >= self._limit:
            minutes = max(1, round((events[0] - cutoff) / 60))
            raise AccountError(f"Too many attempts. Try again in {minutes} min.", 429)

    def record(self, key: str) -> None:
        self._events[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        self._events.pop(key, None)


class AccountService:
    def __init__(
        self, connection: aiosqlite.Connection, cipher: VaultCipher, *, allow_signup: bool = True
    ) -> None:
        self._db = connection
        self._cipher = cipher
        self.allow_signup = allow_signup
        self._per_account = Throttle(limit=5, window_seconds=900)
        self._per_client = Throttle(limit=30, window_seconds=900)
        # Argon2 is expensive on purpose; do not let a burst of logins exhaust memory.
        self._hashing = asyncio.Semaphore(4)
        self._dummy_hash = hash_password(secrets.token_hex(16))

    async def setup(self) -> None:
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA foreign_keys=ON")
        await self._db.executescript(_SCHEMA)
        await self._db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
        await self._db.commit()

    # -- accounts --------------------------------------------------------------------------

    async def sign_up(self, email: str, password: str, client: str) -> User:
        if not self.allow_signup:
            raise AccountError("Sign-up is turned off on this server.", 403)
        self._per_client.check(client)
        email = email.strip().lower()
        if len(email) > 254 or not _EMAIL.match(email):
            raise AccountError("Enter a valid email address.")
        if len(password) < 10:
            raise AccountError("Use at least 10 characters for the password.")
        if password.lower() in {email, email.split("@")[0]}:
            raise AccountError("The password must not be your email address.")
        self._per_client.record(client)
        user = User(id=uuid.uuid4().hex, email=email)
        async with self._hashing:
            encoded = await asyncio.to_thread(hash_password, password)
        try:
            await self._db.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?)", (user.id, email, encoded, _now())
            )
        except aiosqlite.IntegrityError as exc:
            await self._db.rollback()
            raise AccountError("An account with this email already exists.", 409) from exc
        await self._db.commit()
        return user

    async def log_in(self, email: str, password: str, client: str) -> User:
        email = email.strip().lower()
        account = f"{email}|{client}"
        self._per_account.check(account)
        self._per_client.check(client)
        row = await self._one("SELECT id, password_hash FROM users WHERE email = ?", email)
        async with self._hashing:
            # Hash even for unknown emails, so that timing does not reveal who has an account.
            valid = await asyncio.to_thread(
                verify_password, password, row[1] if row else self._dummy_hash
            )
        if row is None or not valid:
            self._per_account.record(account)
            self._per_client.record(client)
            raise AccountError("Email or password is incorrect.", 401)
        self._per_account.clear(account)
        return User(id=row[0], email=email)

    # -- sessions --------------------------------------------------------------------------

    async def open_session(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        await self._db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?)",
            (_digest(token), user.id, time.time() + SESSION_SECONDS),
        )
        await self._db.commit()
        return token

    async def session_user(self, token: str) -> User | None:
        row = await self._one(
            "SELECT u.id, u.email FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?",
            _digest(token),
            time.time(),
        )
        return User(id=row[0], email=row[1]) if row else None

    async def close_session(self, token: str) -> None:
        await self._db.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))
        await self._db.commit()

    # -- vault -----------------------------------------------------------------------------

    async def store_token(
        self, user_id: str, token: str, login: str, expires_at: str | None
    ) -> StoredToken:
        stored = StoredToken(
            login=login, last4=token[-4:], expires_at=expires_at, updated_at=_now()
        )
        blob = self._cipher.encrypt(token, owner=user_id)
        await self._db.execute(
            "INSERT OR REPLACE INTO github_tokens VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, blob, stored.login, stored.last4, stored.expires_at, stored.updated_at),
        )
        await self._db.commit()
        return stored

    async def token_info(self, user_id: str) -> StoredToken | None:
        row = await self._one(
            "SELECT login, last4, expires_at, updated_at FROM github_tokens WHERE user_id = ?",
            user_id,
        )
        if row is None:
            return None
        return StoredToken(login=row[0], last4=row[1], expires_at=row[2], updated_at=row[3])

    async def reveal_token(self, user_id: str) -> tuple[str, str] | None:
        """Return (token, login) for calling GitHub. Never pass the result to a response."""
        row = await self._one(
            "SELECT ciphertext, login FROM github_tokens WHERE user_id = ?", user_id
        )
        if row is None or (token := self._cipher.decrypt(row[0], owner=user_id)) is None:
            return None
        return token, row[1]

    async def delete_token(self, user_id: str) -> None:
        await self._db.execute("DELETE FROM github_tokens WHERE user_id = ?", (user_id,))
        await self._db.commit()

    async def _one(self, query: str, *values: object) -> aiosqlite.Row | None:
        cursor = await self._db.execute(query, values)
        return await cursor.fetchone()


def _digest(token: str) -> str:
    # The token is 256 random bits, so a fast hash is enough here.
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat()
