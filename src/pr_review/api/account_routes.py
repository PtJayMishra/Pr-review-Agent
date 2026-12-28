"""Sign-up, login and the GitHub token vault."""

from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, SecretStr

from pr_review.accounts.service import AccountError, AccountService, StoredToken, User
from pr_review.api.security import (
    COOKIE,
    get_accounts,
    get_user,
    require_same_site,
    set_session_cookie,
)
from pr_review.config import Settings

router = APIRouter(dependencies=[Depends(require_same_site)])
Accounts = Annotated[AccountService, Depends(get_accounts)]
CurrentUser = Annotated[User, Depends(get_user)]


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: SecretStr = Field(max_length=200)


class TokenBody(BaseModel):
    token: SecretStr = Field(max_length=500)


class AccountView(BaseModel):
    email: str
    github: StoredToken | None


class Config(BaseModel):
    allow_signup: bool


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/auth/config")
async def config(accounts: Accounts) -> Config:
    return Config(allow_signup=accounts.allow_signup)


@router.post("/auth/signup", status_code=201)
async def sign_up(
    body: Credentials, request: Request, response: Response, accounts: Accounts
) -> AccountView:
    user = await accounts.sign_up(body.email, body.password.get_secret_value(), _client(request))
    set_session_cookie(request, response, await accounts.open_session(user))
    return AccountView(email=user.email, github=None)


@router.post("/auth/login")
async def log_in(
    body: Credentials, request: Request, response: Response, accounts: Accounts
) -> AccountView:
    user = await accounts.log_in(body.email, body.password.get_secret_value(), _client(request))
    set_session_cookie(request, response, await accounts.open_session(user))
    return AccountView(email=user.email, github=await accounts.token_info(user.id))


@router.post("/auth/logout", status_code=204)
async def log_out(request: Request, response: Response, accounts: Accounts) -> None:
    if token := request.cookies.get(COOKIE):
        await accounts.close_session(token)
    response.delete_cookie(COOKIE, path="/")


@router.get("/auth/me")
async def me(user: CurrentUser, accounts: Accounts) -> AccountView:
    return AccountView(email=user.email, github=await accounts.token_info(user.id))


@router.put("/vault/github")
async def save_token(
    body: TokenBody, request: Request, user: CurrentUser, accounts: Accounts
) -> StoredToken:
    token = body.token.get_secret_value().strip()
    if len(token) < 20 or not token.isascii() or any(c.isspace() for c in token):
        raise AccountError("That does not look like a GitHub token.")
    settings: Settings = request.app.state.settings
    # Check it before saving, so that a typo shows up now and not in the middle of a review.
    try:
        async with httpx.AsyncClient(
            base_url=settings.github_api_url,
            timeout=15,
            transport=request.app.state.github_transport,
        ) as http:
            answer = await http.get("/user", headers={"Authorization": f"Bearer {token}"})
    except httpx.TransportError as exc:
        raise AccountError("GitHub could not be reached. Try again.", 503) from exc
    if answer.status_code == 401:
        raise AccountError("GitHub does not accept this token. It may be expired or mistyped.")
    if not answer.is_success:
        raise AccountError(f"GitHub could not check the token (HTTP {answer.status_code}).", 503)
    expires = answer.headers.get("github-authentication-token-expiration")
    return await accounts.store_token(user.id, token, answer.json()["login"], expires)


@router.delete("/vault/github", status_code=204)
async def delete_token(user: CurrentUser, accounts: Accounts) -> None:
    await accounts.delete_token(user.id)
