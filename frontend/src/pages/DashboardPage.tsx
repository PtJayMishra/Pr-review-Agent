import { type FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { StatusLabel } from "../components/Status";
import { Strip } from "../components/Strip";
import { Button, Field, Notice, Skeleton, useTitle, useToast } from "../components/ui";
import { isPullRequestUrl, parseGitHubDate, plural, prName, timeAgo } from "../lib/format";
import { useAccount, useReviews, useStartReview } from "../lib/queries";
import type { ReviewListItem } from "../lib/types";

export default function DashboardPage() {
  useTitle("Reviews");
  return (
    <main className="page">
      <StartReview />
      <RecentReviews />
    </main>
  );
}

function StartReview() {
  const github = useAccount().data?.github;
  const [params] = useSearchParams();
  const [url, setUrl] = useState(params.get("url") ?? "");
  const [invalid, setInvalid] = useState(false);
  const start = useStartReview();
  const navigate = useNavigate();
  const toast = useToast();
  const expires = github?.expires_at ? parseGitHubDate(github.expires_at) : null;
  const expired = expires !== null && expires.getTime() < Date.now();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (start.isPending) return;
    if (!isPullRequestUrl(url)) return setInvalid(true);
    // Settings brings the user back here with the address still filled in.
    if (!github) return void navigate(`/settings?url=${encodeURIComponent(url.trim())}`);
    start.mutate(
      { url: url.trim() },
      {
        onSuccess: (review) => {
          if (review.status !== "running") toast("You already reviewed this commit.");
          void navigate(`/reviews/${review.review_id}`);
        },
      },
    );
  };

  const error = invalid
    ? "Enter a pull request URL like https://github.com/owner/repo/pull/123"
    : start.isError ? start.error.message : null;
  return (
    <section className="stack">
      <h1 className="page-title">Review a pull request</h1>
      {!github && (
        <Notice tone="neutral" title="Add a GitHub token to start" action={<Link className="button button-secondary" to="/settings">Add token</Link>}>
          <p className="muted">It lets the reviewer read your pull requests and post what you approve.</p>
        </Notice>
      )}
      {expired && (
        <Notice tone="danger" title="Your GitHub token has expired" action={<Link className="button button-secondary" to="/settings">Replace token</Link>} />
      )}
      <form className="start-form" onSubmit={submit} noValidate>
        <Field
          label="Pull request URL" type="url" inputMode="url" placeholder="https://github.com/owner/repo/pull/123"
          value={url} error={error} readOnly={start.isPending} spellCheck={false}
          help="Nothing is posted to GitHub until you submit."
          onChange={(e) => { setUrl(e.target.value); setInvalid(false); start.reset(); }}
        />
        <Button type="submit" variant="primary" busy={start.isPending} className="start-button">
          {start.isPending ? "Starting" : "Start review"}
        </Button>
      </form>
    </section>
  );
}

function RecentReviews() {
  const reviews = useReviews();
  const [all, setAll] = useState(false);
  return (
    <section className="stack" aria-labelledby="recent">
      <h2 className="section-title" id="recent">Recent reviews</h2>
      {reviews.isPending && <Skeleton label="Loading reviews" />}
      {reviews.isError && !reviews.data && (
        <Notice tone="danger" title="Your reviews could not be loaded" action={<Button onClick={() => reviews.refetch()}>Try again</Button>}>
          <p>{reviews.error.message}</p>
        </Notice>
      )}
      {reviews.data?.length === 0 && <p className="muted">No reviews yet. Paste a pull request URL above to start one.</p>}
      {reviews.data && reviews.data.length > 0 && (
        <ul className="reviews">
          {sorted(reviews.data).slice(0, all ? undefined : 20).map((review) => (
            <li key={review.review_id}><ReviewRow review={review} /></li>
          ))}
        </ul>
      )}
      {reviews.data && reviews.data.length > 20 && !all && <div><Button variant="quiet" onClick={() => setAll(true)}>Show older reviews</Button></div>}
    </section>
  );
}

/** Reviews that need the user come first; otherwise the server's order, newest first, is kept. */
const sorted = (reviews: ReviewListItem[]) =>
  [...reviews].sort((a, b) => Number(b.status === "awaiting_approval") - Number(a.status === "awaiting_approval"));

function ReviewRow({ review }: { review: ReviewListItem }) {
  const incomplete = review.quality?.verdict.includes("incomplete") ?? false;
  const scored = review.quality !== null && review.quality.verdict !== "Nothing to review";
  return (
    <Link className="review-row" to={`/reviews/${review.review_id}`}>
      <span>
        <span className="review-name">{review.pr_title || prName(review.pr)}</span>
        <span className="small subtle">
          <span className="mono">{prName(review.pr)}</span>
          {review.total !== null && ` ${plural(review.total, "finding")}`}
        </span>
      </span>
      <StatusLabel status={review.status} incomplete={incomplete} />
      {scored && review.severity_counts ? (
        <>
          <Strip mini partial={incomplete} score={review.quality!.score} counts={review.severity_counts} />
          <span className="review-score"><span className="sr-only">Score {incomplete ? "at most " : ""}</span>{incomplete && <span aria-hidden="true">≤ </span>}{review.quality!.score}</span>
        </>
      ) : <><span /><span /></>}
      <span className="review-time small subtle">{timeAgo(review.created_at)}</span>
    </Link>
  );
}
