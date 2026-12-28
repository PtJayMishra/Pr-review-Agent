"""HTTP API."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from pr_review import __version__
from pr_review.config import Settings
from pr_review.domain.errors import (
    GitHubNotFoundError,
    GitHubPermanentError,
    InvalidPullRequestURL,
    ReviewConflictError,
    ReviewError,
    ReviewNotFoundError,
    TransientError,
)
from pr_review.domain.models import ApprovalDecision, ReviewRecord
from pr_review.observability import configure_logging
from pr_review.review.markdown import full_report
from pr_review.service import ReviewService, create_service

_STATUS: list[tuple[type[ReviewError], int]] = [
    (InvalidPullRequestURL, 422),
    (ReviewNotFoundError, 404),
    (ReviewConflictError, 409),
    (GitHubNotFoundError, 404),
    (GitHubPermanentError, 502),
    (TransientError, 503),
]


class StartReview(BaseModel):
    pr_url: str = Field(max_length=500, examples=["https://github.com/owner/repo/pull/123"])
    force: bool = Field(default=False, description="Review again even if this commit was reviewed")


def get_service(request: Request) -> ReviewService:
    service: ReviewService = request.app.state.service
    return service


# Module level, because FastAPI resolves annotations from the module's namespace.
bearer = HTTPBearer(auto_error=False)
Service = Annotated[ReviewService, Depends(get_service)]
ServiceFactory = Callable[[Settings], AbstractAsyncContextManager[ReviewService]]


def create_app(
    settings: Settings | None = None, service_factory: ServiceFactory = create_service
) -> FastAPI:
    settings = settings or Settings()
    if settings.api_auth_token is None and not settings.api_allow_unauthenticated:
        raise RuntimeError(
            "Set API_AUTH_TOKEN. For local development only, API_ALLOW_UNAUTHENTICATED=true "
            "turns authentication off."
        )
    expected = settings.api_auth_token.get_secret_value() if settings.api_auth_token else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings)
        async with service_factory(settings) as service:
            app.state.service = service
            await service.recover()
            yield

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        if expected is None:
            return
        given = credentials.credentials if credentials else ""
        if not secrets.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Invalid or missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    app = FastAPI(title="PR Review", version=__version__, lifespan=lifespan)
    guarded = [Depends(authenticate)]

    @app.exception_handler(ReviewError)
    async def on_review_error(request: Request, exc: ReviewError) -> JSONResponse:
        code = next((code for kind, code in _STATUS if isinstance(exc, kind)), 500)
        return JSONResponse({"detail": str(exc)}, status_code=code)

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/reviews", status_code=202, dependencies=guarded)
    async def start_review(body: StartReview, service: Service) -> ReviewRecord:
        return await service.start(body.pr_url, force=body.force)

    @app.get("/reviews/{review_id}", dependencies=guarded)
    async def get_review(review_id: str, service: Service) -> ReviewRecord:
        return await service.get(review_id)

    @app.get("/reviews/{review_id}/report", dependencies=guarded, response_class=PlainTextResponse)
    async def get_report(review_id: str, service: Service) -> PlainTextResponse:
        record = await service.get(review_id)
        if record.report is None:
            raise ReviewConflictError(f"No report yet: the review is {record.status.value}")
        return PlainTextResponse(full_report(record.report), media_type="text/markdown")

    @app.post("/reviews/{review_id}/decision", status_code=202, dependencies=guarded)
    async def decide(review_id: str, body: ApprovalDecision, service: Service) -> ReviewRecord:
        return await service.decide(review_id, body)

    @app.post("/reviews/{review_id}/resume", status_code=202, dependencies=guarded)
    async def resume(review_id: str, service: Service) -> ReviewRecord:
        return await service.resume(review_id)

    return app
