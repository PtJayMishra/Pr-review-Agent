"""HTTP API, and the web interface when it has been built."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pr_review import __version__
from pr_review.accounts.service import AccountError
from pr_review.api import account_routes
from pr_review.api.security import Caller, get_caller, security_headers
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
from pr_review.domain.models import (
    ApprovalDecision,
    PullRequestRef,
    QualityAssessment,
    ReviewRecord,
    ReviewStatus,
)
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


class DecisionBody(BaseModel):
    approved: bool
    finding_ids: list[str] | None = Field(default=None, description="null means every finding")
    note: str | None = Field(default=None, max_length=2000)
    reviewer: str = Field(
        default="api", min_length=1, max_length=200, description="Ignored for signed-in users"
    )


class ReviewView(ReviewRecord):
    progress: dict[str, str] = Field(default_factory=dict)


class ReviewListItem(BaseModel):
    review_id: str
    pr: PullRequestRef
    pr_title: str
    status: ReviewStatus
    created_at: datetime
    total: int | None
    severity_counts: dict[str, int] | None
    quality: QualityAssessment | None


def get_service(request: Request) -> ReviewService:
    service: ReviewService = request.app.state.service
    return service


# Module level, because FastAPI resolves annotations from the module's namespace.
Service = Annotated[ReviewService, Depends(get_service)]
CurrentCaller = Annotated[Caller, Depends(get_caller)]
ServiceFactory = Callable[[Settings], AbstractAsyncContextManager[ReviewService]]
reviews = APIRouter(prefix="/reviews")


async def owned_review(review_id: str, service: Service, caller: CurrentCaller) -> ReviewRecord:
    record = await service.get(review_id)
    if record.owner_id != caller.owner_id:
        # The same answer as for an unknown id, so that ids cannot be probed.
        raise ReviewNotFoundError(f"No review with id {review_id}")
    return record


OwnedReview = Annotated[ReviewRecord, Depends(owned_review)]


def _view(service: ReviewService, record: ReviewRecord) -> ReviewView:
    return ReviewView(**dict(record), progress=service.progress(record.review_id))


@reviews.post("", status_code=202)
async def start_review(body: StartReview, service: Service, caller: CurrentCaller) -> ReviewView:
    record = await service.start(body.pr_url, force=body.force, owner_id=caller.owner_id)
    return _view(service, record)


@reviews.get("")
async def list_reviews(service: Service, caller: CurrentCaller) -> list[ReviewListItem]:
    return [
        ReviewListItem(
            review_id=r.review_id,
            pr=r.pr,
            pr_title=r.pr_title,
            status=r.status,
            created_at=r.created_at,
            total=r.report.total if r.report else None,
            severity_counts=r.report.severity_counts if r.report else None,
            quality=r.report.quality if r.report else None,
        )
        for r in await service.list_recent(caller.owner_id)
    ]


@reviews.get("/{review_id}")
async def get_review(record: OwnedReview, service: Service) -> ReviewView:
    return _view(service, record)


@reviews.get("/{review_id}/report", response_class=PlainTextResponse)
async def get_report(record: OwnedReview) -> PlainTextResponse:
    if record.report is None:
        raise ReviewConflictError(f"No report yet: the review is {record.status.value}")
    return PlainTextResponse(full_report(record.report), media_type="text/markdown")


@reviews.post("/{review_id}/decision", status_code=202)
async def decide(
    record: OwnedReview, body: DecisionBody, service: Service, caller: CurrentCaller
) -> ReviewView:
    decision = ApprovalDecision(
        approved=body.approved,
        finding_ids=body.finding_ids,
        note=body.note,
        reviewer=caller.user.email if caller.user else body.reviewer,
    )
    return _view(service, await service.decide(record.review_id, decision))


@reviews.post("/{review_id}/resume", status_code=202)
async def resume(record: OwnedReview, service: Service) -> ReviewView:
    return _view(service, await service.resume(record.review_id))


def create_app(
    settings: Settings | None = None,
    service_factory: ServiceFactory = create_service,
    github_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or Settings()
    if not (settings.api_auth_token or settings.vault_key or settings.api_allow_unauthenticated):
        raise RuntimeError(
            "Run `pr-review init` to turn on accounts and the web interface, or set "
            "API_AUTH_TOKEN for API access only."
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings)
        async with service_factory(settings) as service:
            app.state.service = service
            await service.recover()
            yield

    app = FastAPI(title="PR Review", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.github_transport = github_transport
    app.middleware("http")(security_headers)

    @app.exception_handler(ReviewError)
    async def on_review_error(request: Request, exc: ReviewError) -> JSONResponse:
        if isinstance(exc, AccountError):
            code = exc.status_code
        else:
            code = next((code for kind, code in _STATUS if isinstance(exc, kind)), 500)
        return JSONResponse({"detail": str(exc)}, status_code=code)

    @app.exception_handler(RequestValidationError)
    async def on_invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default answer repeats the input, which could be a password or a token.
        errors = [f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors()]
        return JSONResponse({"detail": "; ".join(errors)}, status_code=422)

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    app.include_router(account_routes.router, prefix="/api")
    app.include_router(reviews, prefix="/api")

    index = settings.frontend_dir / "index.html"
    if index.is_file():
        app.mount("/assets", StaticFiles(directory=settings.frontend_dir / "assets"))

        @app.get("/{path:path}", include_in_schema=False)
        async def web_interface(path: str) -> FileResponse:
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404)
            # Page addresses are resolved in the browser. The page names hashed asset files, so
            # it must be fetched fresh after an update.
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app
