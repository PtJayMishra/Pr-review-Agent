import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { FindingRow } from "../components/FindingRow";
import { Strip } from "../components/Strip";
import { Icon, SEVERITY_ICON, Spinner } from "../components/icons";
import { Button, ConfirmDialog, Notice, Skeleton, useTitle, useToast } from "../components/ui";
import { ApiError } from "../lib/api";
import { AGENT_LABEL, deductions, plural, prName, sumText } from "../lib/format";
import { useAccount, useDecision, useResume, useReview, useStartReview } from "../lib/queries";
import { SEVERITIES, type AgentName, type Report, type Review, type Severity } from "../lib/types";

const ORDER: AgentName[] = ["security", "bug", "style"];

export default function ReviewPage() {
  const id = useParams().id!;
  // A new key per review: ticks and open rows must not carry over to another one.
  return <ReviewLoader key={id} id={id} />;
}

function ReviewLoader({ id }: { id: string }) {
  const query = useReview(id);
  const review = query.data;
  if (!review) {
    if (query.isPending) return <main className="page"><Skeleton label="Loading review" rows={6} /></main>;
    const missing = query.error instanceof ApiError && query.error.status === 404;
    return (
      <main className="page">
        {missing ? (
          <div className="stack">
            <h1 className="page-title">No review at this address</h1>
            <p><Link to="/">Go to your reviews</Link></p>
          </div>
        ) : (
          <Notice tone="danger" title="This review could not be loaded" action={<Button onClick={() => query.refetch()}>Try again</Button>}>
            <p>{query.error?.message}</p>
          </Notice>
        )}
      </main>
    );
  }
  return <ReviewView review={review} offline={query.isError} />;
}

function ReviewView({ review, offline }: { review: Review; offline: boolean }) {
  const { report, status } = review;
  const cancelling = status === "running" && review.decision?.approved === false;
  const analysing = status === "running" && !cancelling;
  // The strip is only animated for someone who watched the review finish.
  const watched = useRef(false);
  const [announcement, setAnnouncement] = useState("");
  useEffect(() => {
    if (analysing) watched.current = true;
    else if (watched.current && report)
      setAnnouncement(`Review ready: ${report.quality.verdict}, ${report.quality.score} of 100.`);
  }, [analysing, report]);
  const title = review.pr_title || prName(review.pr);
  useTitle(status === "awaiting_approval" ? `Ready: ${title}` : title);

  return (
    <main className="page">
      <p className="sr-only" role="status">{announcement}</p>
      <header>
        <h1 className="page-title">{title}</h1>
        <div className="split muted">
          <span><span className="mono">{prName(review.pr)}</span> at <span className="mono">{review.head_sha.slice(0, 7)}</span></span>
          <a href={review.pr_url} target="_blank" rel="noreferrer">View on GitHub</a>
        </div>
      </header>
      {offline && <Notice tone="warning" title="Connection lost"><p>The review continues on the server. Reconnecting.</p></Notice>}
      {analysing ? <Progress review={review} /> : (
        <>
          <Outcome review={review} />
          {report && status !== "failed" && <Conclusion review={review} report={report} animate={watched.current} />}
        </>
      )}
    </main>
  );
}

/* While the agents work */

function Progress({ review }: { review: Review }) {
  const steps = review.progress;
  const agentsStarted = ORDER.some((agent) => steps[`${agent}_agent`]);
  const agentsDone = steps.collect_results === "done" && steps.schedule_retry !== "running" &&
    ORDER.every((agent) => steps[`${agent}_agent`] !== "running");
  return (
    <section className="stack">
      <div className="split">
        <h2 className="section-title">
          {!agentsStarted ? "Fetching the pull request" : agentsDone ? "Checking and merging findings" : "Reviewing"}
        </h2>
        <Elapsed since={review.created_at} />
      </div>
      <div className="strip" aria-hidden="true" />
      <p className="muted">The score appears when all three agents finish.</p>
      <ul className="agents">
        {ORDER.map((agent) => <AgentRow key={agent} agent={agent} step={steps[`${agent}_agent`]} />)}
      </ul>
      <p className="muted">You can leave this page. The review keeps running.</p>
    </section>
  );
}

function AgentRow({ agent, step }: { agent: AgentName; step?: "running" | "done" | "failed" }) {
  const view = {
    waiting: [<Icon name="circle" className="subtle" />, "Waiting"],
    running: [<Spinner />, "Analysing"],
    done: [<Icon name="tick" className="status-success" />, "Finished"],
    failed: [<Icon name="triangle" className="icon-medium" />, "Had a problem. Failed parts are tried again."],
  }[step ?? "waiting"];
  return <li className="agent">{view[0]}<span className="agent-name">{AGENT_LABEL[agent]}</span><span className="muted">{view[1]}</span></li>;
}

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - Date.parse(since)) / 1000));
  return <span className="muted sum">Elapsed {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</span>;
}

/* What happened to a review that is no longer waiting */

function Outcome({ review }: { review: Review }) {
  const resume = useResume(review.review_id);
  const start = useStartReview();
  const navigate = useNavigate();
  const again = (force: boolean, label: string) => (
    <Button
      busy={start.isPending}
      onClick={() => start.mutate({ url: review.pr_url, force }, { onSuccess: (next) => void navigate(`/reviews/${next.review_id}`) })}
    >
      {start.isPending ? "Starting" : label}
    </Button>
  );
  const failure = start.error ?? resume.error;
  const notice = (() => {
    switch (review.status) {
      case "running":
        return <Notice tone="neutral" title="Cancelling the review" />;
      case "published": {
        const result = review.publish_result;
        const inline = result?.inline_comments ?? 0;
        const rest = result?.summary_only_findings ?? 0;
        const repeated = result?.skipped_existing ?? 0;
        return (
          <Notice
            tone="success" title="Posted to GitHub"
            action={result?.review_url && <a className="button button-secondary" href={result.review_url} target="_blank" rel="noreferrer">View on GitHub</a>}
          >
            <p>
              {inline > 0 ? plural(inline, "line comment") : "The summary was posted"}
              {rest > 0 && `${inline > 0 ? ", " : " with "}${plural(rest, "finding")} in the summary`}.
              {repeated > 0 && ` ${plural(repeated, "finding was", "findings were")} already on the pull request and not repeated.`}
            </p>
          </Notice>
        );
      }
      case "rejected":
        return <Notice tone="neutral" title="Review cancelled" action={again(true, "Review again")}><p>Nothing was posted.</p></Notice>;
      case "stale":
        return <Notice tone="warning" title="The pull request changed" action={again(false, "Review latest commit")}><p>{review.error}. Nothing was posted.</p></Notice>;
      case "interrupted":
        return (
          <Notice
            tone="warning" title="Review paused"
            action={<Button busy={resume.isPending} onClick={() => resume.mutate(undefined)}>Resume review</Button>}
          >
            <p>
              {review.decision?.approved
                ? "Posting stopped before GitHub confirmed it. Resuming checks what is already there and does not post twice."
                : "The review stopped before it finished. Resuming continues from where it stopped."}
            </p>
            <p className="small muted">{review.error}</p>
          </Notice>
        );
      case "failed":
        return <Notice tone="danger" title="Review failed" action={again(false, "Try again")}><p>{review.error}</p></Notice>;
      default:
        return null;
    }
  })();
  if (!notice) return null;
  return (
    <div className="stack">
      {notice}
      {failure && <Notice tone="danger" title="That did not work"><p>{failure.message}</p></Notice>}
    </div>
  );
}

/* Verdict, findings and the decision */

function Conclusion({ review, report, animate }: { review: Review; report: Report; animate: boolean }) {
  const editable = review.status === "awaiting_approval";
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const [filter, setFilter] = useState<Severity | null>(null);

  // Once decided, show what was decided, also after a reload.
  const posted = useMemo(() => {
    if (editable || !review.decision?.approved) return null;
    return new Set(review.decision.finding_ids ?? report.findings.map((f) => f.id));
  }, [editable, review.decision, report.findings]);
  const isChecked = (id: string) => (posted ? posted.has(id) : !unticked.has(id));
  const selected = report.findings.filter((f) => isChecked(f.id));
  const visible = filter ? report.findings.filter((f) => f.severity === filter) : report.findings;

  const setChecked = useCallback((ids: string[], checked: boolean) => {
    setUnticked((current) => {
      const next = new Set(current);
      for (const id of ids) checked ? next.delete(id) : next.add(id);
      return next;
    });
  }, []);
  const check = useCallback((id: string, checked: boolean) => setChecked([id], checked), [setChecked]);
  const toggle = useCallback((id: string) => {
    setOpened((current) => {
      const next = new Set(current);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }, []);
  const pick = (id: string) => {
    setFilter(null);
    setOpened((current) => new Set(current).add(id));
    requestAnimationFrame(() => document.getElementById(`finding-${id}`)?.scrollIntoView({ block: "center" }));
  };

  const outcome = (id: string) =>
    review.status === "published" ? (posted?.has(id) ? "Posted" : "Not posted") : review.status === "rejected" ? "Not posted" : undefined;

  return (
    <>
      <Verdict report={report} animate={animate} filter={filter} onFilter={setFilter} onPick={pick} />
      {report.coverage.files_reviewed > 0 && ORDER.map((agent) => {
        const own = visible.filter((f) => f.agent === agent);
        const failures = report.coverage.failures.filter((f) => f.startsWith(`${agent} agent`));
        if (filter && own.length === 0) return null;
        const ticked = own.filter((f) => isChecked(f.id)).length;
        return (
          <section key={agent} aria-labelledby={`agent-${agent}`}>
            <div className="group-head">
              {editable && own.length > 0 && (
                <label className="check">
                  <input
                    type="checkbox" checked={ticked === own.length}
                    ref={(element) => { if (element) element.indeterminate = ticked > 0 && ticked < own.length; }}
                    onChange={() => setChecked(own.map((f) => f.id), ticked < own.length)}
                  />
                  <span className="sr-only">Post all {AGENT_LABEL[agent]} findings</span>
                </label>
              )}
              <h2 className="section-title" id={`agent-${agent}`}>{AGENT_LABEL[agent]}</h2>
              <span className="muted">{own.length > 0 && plural(own.length, "finding")}</span>
            </div>
            {failures.length > 0 && (
              <Notice tone="warning" title={`${AGENT_LABEL[agent]} did not finish`}>
                <ul className="small">{failures.map((text) => <li key={text}>{text}</li>)}</ul>
              </Notice>
            )}
            {own.length === 0 && failures.length === 0 && <p className="muted" style={{ paddingTop: 12 }}>No findings.</p>}
            <ul>
              {own.map((finding) => (
                <FindingRow
                  key={finding.id} finding={finding} checked={isChecked(finding.id)} open={opened.has(finding.id)}
                  editable={editable} outcome={outcome(finding.id)} onCheck={check} onToggle={toggle}
                />
              ))}
            </ul>
          </section>
        );
      })}
      {report.rejected.length > 0 && (
        <details>
          <summary>{plural(report.rejected.length, "suggestion")} discarded by the checks</summary>
          <ul className="small muted">
            {report.rejected.map((r, i) => <li key={i}>{r.title} (<span className="mono">{r.path}:{r.line}</span>): {r.reason}</li>)}
          </ul>
        </details>
      )}
      {(editable || review.status === "publishing") && (
        <DecisionBar
          review={review} report={report} selected={selected.map((f) => f.id)}
          hidden={filter ? selected.filter((f) => f.severity !== filter).length : 0}
        />
      )}
    </>
  );
}

const failedAgents = (report: Report) =>
  ORDER.filter((agent) => report.coverage.failures.some((f) => f.startsWith(`${agent} agent`))).map((a) => AGENT_LABEL[a]);

interface VerdictProps {
  report: Report;
  animate: boolean;
  filter: Severity | null;
  onFilter: (severity: Severity | null) => void;
  onPick: (id: string) => void;
}

function Verdict({ report, animate, filter, onFilter, onPick }: VerdictProps) {
  const { quality, coverage, severity_counts: counts } = report;
  const partial = coverage.failures.length > 0;
  const [showSkipped, setShowSkipped] = useState(false);
  const total = deductions(counts);
  const failed = failedAgents(report);
  return (
    <section className={`verdict ${partial ? "verdict-partial" : ""}`} aria-label="Conclusion">
      <div className="verdict-head">
        <h2 className="verdict-words">{partial ? "Incomplete review" : quality.verdict}</h2>
        {coverage.files_reviewed > 0 && (
          <p className="verdict-score">{partial && <span>at most </span>}{quality.score} <span>/ 100</span></p>
        )}
      </div>
      {partial ? (
        <div>
          <p><strong>{failed.join(" and ") || "An agent"} did not finish, so problems may be missing.</strong></p>
          <p>Found so far: {quality.verdict.replace(" (incomplete review)", "")}</p>
        </div>
      ) : <p>{quality.summary}</p>}
      {coverage.files_reviewed > 0 && (
        <>
          <Strip score={quality.score} counts={counts} findings={report.findings} partial={partial} animate={animate && !partial} onPick={onPick} />
          <p className="sum muted">
            {total > 100 ? `Deductions add up to ${total}, so the score is 0.` : sumText(counts, quality.score)}
            {partial && `, before anything ${failed.join(" or ") || "the failed agent"} would have found`}
          </p>
          {report.total > 0 && (
            <div className="counts" role="group" aria-label="Filter by severity">
              {SEVERITIES.map((s) => {
                const label = `${counts[s]} ${s[0]!.toUpperCase()}${s.slice(1)}`;
                return counts[s] === 0 ? <span key={s} className="count-zero small muted">{label}</span> : (
                  <Button key={s} className="count" aria-pressed={filter === s} onClick={() => onFilter(filter === s ? null : s)}>
                    <Icon name={SEVERITY_ICON[s]} className={`icon-${s}`} />{label}
                  </Button>
                );
              })}
              <Button className="count" aria-pressed={filter === null} onClick={() => onFilter(null)}>All</Button>
            </div>
          )}
        </>
      )}
      <div className="muted">
        {coverage.files_reviewed} of {plural(coverage.files_changed, "file")} reviewed.{" "}
        {coverage.skipped.length > 0 && (
          <Button variant="quiet" aria-expanded={showSkipped} onClick={() => setShowSkipped(!showSkipped)}>
            {showSkipped ? "Hide" : "Show"} the {coverage.skipped.length} skipped
          </Button>
        )}
        {showSkipped && <ul className="small">{coverage.skipped.map((s) => <li key={s.path}><span className="mono">{s.path}</span>: {s.reason}</li>)}</ul>}
      </div>
    </section>
  );
}

interface DecisionProps {
  review: Review;
  report: Report;
  selected: string[];
  hidden: number;
}

function DecisionBar({ review, report, selected, hidden }: DecisionProps) {
  const [asking, setAsking] = useState<"submit" | "cancel" | null>(null);
  const decision = useDecision(review.review_id);
  const github = useAccount().data?.github;
  const toast = useToast();
  const posting = review.status === "publishing";
  const nothingFound = report.total === 0;
  const blocked = !nothingFound && selected.length === 0;
  const partial = report.coverage.failures.length > 0;
  const what = nothingFound ? "summary" : plural(selected.length, "finding");
  const left = report.total - selected.length;

  const decide = (approved: boolean) =>
    decision.mutate(
      // Always the explicit list: null would mean every finding.
      { approved, findingIds: approved ? selected : null },
      { onSuccess: () => { setAsking(null); if (!approved) toast("Review cancelled. Nothing was posted."); } },
    );
  const close = () => { setAsking(null); decision.reset(); };
  const problem = decision.isError && (
    <Notice tone="danger" title={asking === "cancel" ? "The review was not cancelled" : "Nothing was submitted"}><p>{decision.error.message}</p></Notice>
  );
  return (
    <div className="decision">
      <p className="decision-text">
        {posting ? "Posting to GitHub"
          : blocked ? "Tick at least one finding to submit"
          : nothingFound ? "Ready to post the summary"
          : `${selected.length} of ${plural(report.total, "finding")} selected${hidden ? `, ${hidden} hidden by the filter` : ""}`}
        {partial && !posting && <span className="small icon-medium"> Incomplete review</span>}
      </p>
      <Button disabled={posting} onClick={() => setAsking("cancel")}>Cancel review</Button>
      <Button variant="primary" busy={posting} disabled={blocked || !github} onClick={() => setAsking("submit")}>
        {posting ? "Posting" : `Submit ${what}`}
      </Button>
      {!github && !posting && <p className="small"><Link to="/settings">Add a GitHub token</Link> to submit.</p>}

      <ConfirmDialog
        open={asking === "submit"} busy={decision.isPending} onClose={close} dismissLabel="Go back"
        title={nothingFound ? `Submit the summary to ${prName(review.pr)}?` : `Submit ${what} to ${prName(review.pr)}?`}
        confirm={
          <Button variant="primary" busy={decision.isPending} onClick={() => decide(true)}>
            {decision.isPending ? "Submitting" : `Submit ${what}`}
          </Button>
        }
      >
        <p>
          {nothingFound ? "No findings will be posted, only the summary, " : "They will be posted on GitHub as one review "}
          from {github?.login}. You cannot undo this here.
          {left > 0 && ` ${plural(left, "unticked finding")} will not be posted.`}
        </p>
        {partial && <p><strong>This review is incomplete: {failedAgents(report).join(" and ") || "an agent"} did not finish.</strong></p>}
        {problem}
      </ConfirmDialog>
      <ConfirmDialog
        open={asking === "cancel"} busy={decision.isPending} onClose={close} dismissLabel="Keep reviewing" title="Cancel this review?"
        confirm={
          <Button variant="danger" busy={decision.isPending} onClick={() => decide(false)}>
            {decision.isPending ? "Cancelling" : "Cancel review"}
          </Button>
        }
      >
        <p>Nothing will be posted to GitHub. You cannot submit these findings afterwards.</p>
        {problem}
      </ConfirmDialog>
    </div>
  );
}

