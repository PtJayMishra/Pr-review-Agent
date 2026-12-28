"""Command line: serve the API, review one PR interactively, or run the evaluation."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from pydantic import ValidationError

from pr_review.config import Settings
from pr_review.domain.errors import ReviewError
from pr_review.domain.models import ApprovalDecision, ReviewStatus
from pr_review.observability import configure_logging
from pr_review.review.markdown import full_report
from pr_review.service import create_service


def main() -> None:
    parser = argparse.ArgumentParser(prog="pr-review")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    review = commands.add_parser("review", help="review one pull request")
    review.add_argument("pr_url")
    review.add_argument("--force", action="store_true", help="review again from scratch")
    review.add_argument(
        "--no-publish", action="store_true", help="print the report and leave it unpublished"
    )

    evaluate = commands.add_parser("eval", help="measure review quality (makes paid LLM calls)")
    evaluate.add_argument("--repetitions", type=int, default=1, help="2 or more for consistency")
    evaluate.add_argument("--case", action="append", help="run only this case (repeatable)")
    evaluate.add_argument("--judge", action="store_true", help="grade fixes with an LLM judge")
    evaluate.add_argument("--langsmith", action="store_true", help="record as an experiment")

    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # Windows consoles default to a legacy code page
            stream.reconfigure(encoding="utf-8")
    try:
        if args.command == "serve":
            import uvicorn

            uvicorn.run(
                "pr_review.api.app:create_app",
                factory=True,
                host=args.host,
                port=args.port,
                log_config=None,
            )
        elif args.command == "review":
            sys.exit(asyncio.run(_review(args.pr_url, args.force, not args.no_publish)))
        else:
            from pr_review.evaluation.run import run_evaluation

            settings = Settings()
            configure_logging(settings)
            asyncio.run(
                run_evaluation(
                    settings,
                    repetitions=args.repetitions,
                    only=args.case,
                    judge=args.judge,
                    use_langsmith=args.langsmith,
                )
            )
    except ValidationError as exc:
        # Not str(exc): it would print the offending values, which may be secrets.
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'settings'}: {e['msg']}" for e in exc.errors()
        )
        sys.exit(f"Configuration error: {problems}")
    except (ReviewError, RuntimeError) as exc:
        sys.exit(f"Error: {exc}")


async def _review(pr_url: str, force: bool, publish: bool) -> int:
    settings = Settings()
    if not publish:
        # Never let the auto-publish setting override an explicit --no-publish.
        # A report on a public PR needs no GitHub credentials.
        settings = settings.model_copy(
            update={"review_require_approval": True, "github_allow_anonymous": True}
        )
    configure_logging(settings)
    async with create_service(settings) as service:
        record = await service.start(pr_url, force=force)
        await service.recover_one(record.review_id)
        record = await service.wait(record.review_id)
        if record.report:
            print(full_report(record.report))
        if record.status is ReviewStatus.AWAITING_APPROVAL and publish:
            decision = await asyncio.to_thread(_ask)
            if decision:
                await service.decide(record.review_id, decision)
                record = await service.wait(record.review_id)
        print(f"Review {record.review_id}: {record.status.value}")
        if record.error:
            print(f"Reason: {record.error}")
        if record.publish_result and record.publish_result.review_url:
            print(record.publish_result.review_url)
        return 1 if record.status in {ReviewStatus.FAILED, ReviewStatus.INTERRUPTED} else 0


def _ask() -> ApprovalDecision | None:
    if not sys.stdin.isatty():
        return None
    answer = input("Publish? [a]ll, [n]othing for now, [r]eject, or finding ids: ").strip()
    reviewer = getpass.getuser()
    if answer.lower() in {"", "n"}:
        return None
    if answer.lower() == "r":
        return ApprovalDecision(approved=False, reviewer=reviewer)
    if answer.lower() == "a":
        return ApprovalDecision(approved=True, reviewer=reviewer)
    ids = answer.replace(",", " ").split()
    return ApprovalDecision(approved=True, reviewer=reviewer, finding_ids=ids)


if __name__ == "__main__":
    main()
