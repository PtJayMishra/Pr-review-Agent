"""Who is calling, and browser protections."""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from pr_review.accounts.service import SESSION_SECONDS, AccountError, AccountService, User
from pr_review.config import Settings

COOKIE = "pr_review_session"
CSRF_HEADER = "x-requested-with"
bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class Caller:
    """user is None for the API token, which acts for the server itself."""

    user: User | None

    @property
    def owner_id(self) -> str | None:
        return self.user.id if self.user else None


def get_accounts(request: Request) -> AccountService:
    accounts: AccountService | None = request.app.state.service.accounts
    if accounts is None:
        raise AccountError("Accounts are off. Run `pr-review init` and restart the server.", 503)
    return accounts


def require_same_site(request: Request) -> None:
    """Other sites cannot send a custom header without a CORS grant, which we never give. This
    backs up the cookie's SameSite=Strict."""
    if request.method not in {"GET", "HEAD"} and CSRF_HEADER not in request.headers:
        raise HTTPException(403, f"Missing {CSRF_HEADER} header")


async def get_caller(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Caller:
    settings: Settings = request.app.state.settings
    if credentials:
        expected = settings.api_auth_token
        if expected and secrets.compare_digest(
            credentials.credentials.encode(), expected.get_secret_value().encode()
        ):
            return Caller(None)
        raise _unauthorized()
    accounts: AccountService | None = request.app.state.service.accounts
    token = request.cookies.get(COOKIE)
    if accounts and token:
        require_same_site(request)
        if user := await accounts.session_user(token):
            return Caller(user)
    if settings.api_allow_unauthenticated:
        return Caller(None)
    raise _unauthorized()


async def get_user(caller: Annotated[Caller, Depends(get_caller)]) -> User:
    if caller.user is None:
        raise HTTPException(403, "This needs a signed-in user")
    return caller.user


def _unauthorized() -> HTTPException:
    return HTTPException(401, "Sign in to continue", headers={"WWW-Authenticate": "Bearer"})


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )


async def security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    headers = response.headers
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        headers["Cache-Control"] = "no-store"
    if request.url.path not in {"/docs", "/redoc"}:  # they load their scripts from a CDN
        headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
    return response
