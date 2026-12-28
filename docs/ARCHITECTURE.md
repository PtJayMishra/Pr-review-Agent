# Architecture

## Overview

```mermaid
flowchart TD
    A[fetch_pr] --> B[prepare_context]
    B --> C1[bug_agent] & C2[security_agent] & C3[style_agent]
    B -->|nothing to review| E
    C1 & C2 & C3 --> D[collect_results]
    D -->|retryable failures left| R[schedule_retry]
    R -->|failed agents only| C1 & C2 & C3
    D --> E[validate_results] --> F[aggregate_findings] --> G[generate_report]
    G --> H{{approval_gate: waits for a person}}
    H -->|approved| P[publish_review]
    H -->|rejected| Z([end])
    P --> Z
    A & B & D & P -->|permanent error| X[handle_failure] --> Z
```

Dependencies point inwards. `domain` knows nothing about GitHub, LLMs or LangGraph. `ports.py`
defines what the core needs from outside; adapters implement it; `service.create_service` is the
only place that connects them. Tests and the evaluation swap adapters at the same seam.

| Module | Responsibility |
|---|---|
| `domain/models.py`, `errors.py` | Data types; transient versus permanent errors |
| `domain/diff.py` | Patch parsing and line numbers |
| `domain/redaction.py` | Masking of known credential formats |
| `ports.py` | Interfaces: `LLMProvider`, `GitHubGateway`, `ReviewRepository` |
| `github/` | URL parsing, token and App authentication, REST client, comment markers |
| `llm/` | Claude and LangChain providers; concurrency limit, deadline, tracing |
| `agents/` | Batching, prompts, output schemas, agent runner |
| `review/` | Validation, aggregation, report, Markdown, publishing |
| `graph/` | State, nodes and wiring |
| `service.py`, `storage.py` | Review lifecycle and persistence |
| `api/`, `cli.py` | Entry points |
| `observability.py`, `evaluation/` | Logs, LangSmith, quality measurement |

## Phase 1: structure

**Errors decide the routing.** A transient error (timeout, rate limit) is raised: LangGraph retries
the node, and if that fails the run stops at its checkpoint as `interrupted`. A permanent error (bad
credentials, missing PR) is written to the state, and a conditional edge leads to `handle_failure`.

**The state is a `TypedDict` holding Pydantic models.** Each agent writes only its own key, so
parallel branches cannot conflict.

## Phase 2: GitHub extraction

- **The diff is pinned to a commit.** The files endpoint always shows the latest head, so the
  metadata is read afterwards and the head compared. A push in between ends the run as `stale`.
- **Redaction happens in the adapter**, so the LLM, traces, checkpoints and comments never receive a
  recognised credential. The placeholder names its type, so the leak can still be reported.
- **Rate limits** are waited out up to `GITHUB_MAX_RATE_LIMIT_WAIT_SECONDS`; longer ones interrupt
  the review. Failed writes are not blindly repeated, since GitHub may have applied them.

Tests: `test_github_client.py`, `test_diff_and_batching.py`, `test_redaction_and_urls.py`.

## Phase 3: agents

- **Independent.** Each has its own prompt and output schema and never sees the others' results.
- **Structured output uses the provider's JSON schema mode**, then Pydantic validation. Current
  Claude models reject forced tool calls, the older technique.
- **Claude is called through the official SDK** and not LangChain, for exact control of effort and
  refusal fallback. Security code sometimes triggers safety classifiers; the server-side fallback
  then lets another Claude model answer. `LLM_PROVIDER=langchain` covers other
  providers, including Gemini.
- **Large PRs** are split into batches, by hunk if necessary. One limit on concurrent calls covers
  all agents and reviews. An answer that exceeds the output limit causes the batch to be halved.
  Whatever exceeds `REVIEW_MAX_BATCHES` is listed as unreviewed.
- **PR content is untrusted.** It sits inside a randomly named block, agents have no tools, output is
  bound to a schema, and guidelines come from the base commit. A test case covers prompt injection.

Tests: `test_agents.py`, `test_llm_providers.py`, `test_gemini.py`.

## Phase 4: orchestration

- **The agents share one superstep**, so review time is that of the slowest agent.
- **Retry works per batch.** `collect_results` sends only agents with retryable failures round again,
  and they redo only the failed batches.
- **Partial failure stays visible.** If one agent keeps failing, the others' findings are still
  reported, but the verdict says "incomplete review". If all fail, the run fails.
- **Approval is a LangGraph interrupt**, so a review can wait for days and survive restarts.

Tests: `test_workflow.py`.

## Phase 5: validation and aggregation

- **Grounding.** Each finding must quote the code. The quote must occur in the diff, or the finding is
  rejected. If the quote is right but the line number wrong, the quote wins. Rejected findings are
  listed in the report.
- **Deduplication** merges findings that are close together with similar titles, across agents too,
  and keeps the most severe.
- **Stable ids** hash the file, category and code, not the line number or wording. A later push does
  not cause the same comment again.
- **The quality score is a formula:** 100 minus 40, 20, 7 or 2 per critical, high, medium or low
  finding. The weights are a judgement, set in `review/report.py`.

Tests: `test_validation.py`, `test_aggregation_and_report.py`.

## Phase 6: observability and evaluation

A trace holds the whole run: nodes, LLM calls with latency and tokens, and GitHub requests. The
share of findings a person approves is sent as `findings_accepted` feedback, which measures quality on
real PRs. `LANGSMITH_HIDE_CONTENT=true` keeps code out of LangSmith.

The evaluation runs the production graph on labelled cases, some of them clean code that should
produce nothing.

| Metric | Meaning |
|---|---|
| `bug_recall`, `security_recall`, `style_recall` | Share of labelled issues found |
| `false_positive_rate` | Share of reported bug and security findings that match no label |
| `fix_quality` | Share of fixes an LLM judge accepts (`--judge`) |
| `consistency` | Overlap between repeated runs (`--repetitions`) |

The 11 bundled cases are a smoke test, too few to compare models. Add cases from your own PRs,
especially wrong findings.

Tests: `test_evaluation.py`, `test_observability.py`.

## Phase 7: publishing

- **At most once.** Reviews and comments carry hidden markers. Each attempt looks for them first, so a
  request that timed out after succeeding is not repeated. Only markers from our own account count.
- **Checked again before posting.** If the PR has new commits or is closed, nothing is posted.
- **Always `COMMENT`.** The event is hard-coded; there is no path to approve or request changes.
- **One-click suggestions are conservative.** They appear only if the line range is certain, the
  indentation matches and no masked credential is involved. Otherwise the fix is plain code.
- **Model text is neutralised:** no mentions, HTML, images or forged markers.

## Phase 8: production readiness

- **Idempotent start.** The review id comes from the PR, commit, model and prompt version.
- **Crash recovery.** At startup, unfinished reviews continue from their last checkpoint.
- **One decision wins.** Status changes are compare-and-set in the database.
- **Code is not kept.** Checkpoints are deleted when a review ends. The report, including suggested
  code, stays in `reviews.db`.
- **Closed by default.** The API does not start without a token, and the container runs as a non-root
  user on a read-only file system.

### Scaling

One process handles many reviews, since almost all the time is spent waiting for the LLM. For several
processes, three parts need replacing: `SqliteReviewRepository` by a PostgreSQL version,
`AsyncSqliteSaver` by LangGraph's PostgreSQL checkpointer, and `asyncio.create_task` in
`ReviewService._launch` by a job queue. `recover()` would then need a lease, so that two processes do
not pick up the same review. The graph, agents and adapters stay the same.

## Web interface and accounts

The React app in `frontend/` is served by the same process, so there is no CORS to configure and the
session cookie can be `SameSite=Strict`. Visual decisions are in [DESIGN.md](DESIGN.md). Every page is
a separate download, and finding details are rendered only when opened.

**How a GitHub token is protected**

- It is encrypted with AES-256-GCM before it is stored. The key (`VAULT_KEY`) is in the environment and
  not in the database, so a stolen database alone is useless. Someone who has both, or who controls
  the running server, can read tokens.
- The user id is part of the encryption, so a row copied to another account does not decrypt.
- It never goes back to a browser: the API returns the account name and last four characters only.
- It never enters the workflow state, checkpoints, logs or traces. The GitHub adapter looks it up when
  needed, by the review's owner (`accounts/github_auth.py`).
- A user's review never falls back to the server's own `GITHUB_TOKEN`.

**Accounts.** Passwords are hashed with Argon2id. The session cookie is `HttpOnly`; the database holds
only its hash, and logging out invalidates it. Changes need a custom header, which other sites cannot
send. Failed logins are throttled and do not reveal whether an account exists; sign-up does say when
an email is taken. Someone else's review answers 404, like one that does not exist.

Tests: `test_accounts.py`, and `*.test.ts(x)` in `frontend/src`.
