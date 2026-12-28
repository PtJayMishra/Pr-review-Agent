# pr-review

Reviews GitHub pull requests with three specialised AI agents (bugs, security, style) that run in
parallel on LangGraph. Every finding is checked against the diff, duplicates are merged, and a
person decides what gets posted as inline comments. It never approves, blocks or merges a PR.

How it works and why: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Set up

Needs Python 3.12 or later.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,langchain]"
cp .env.example .env             # then fill it in
```

You need two credentials:

- **GitHub:** a fine-grained token (`GITHUB_TOKEN`) or a GitHub App, with *Pull requests: read and
  write* and *Contents: read*.
- **LLM:** Claude by default. `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`

### Use Gemini instead

Create a key at https://aistudio.google.com/apikey and set:

```bash
LLM_PROVIDER=langchain
LLM_MODEL=google_genai:gemini-3.8-flash   # strongest, paid only: google_genai:gemini-4-carbon
LLM_API_KEY=...
LLM_REQUESTS_PER_MINUTE=10                # for the free tier; leave out on a paid plan
```

Google uses free-tier prompts to improve its products, so use a paid key for private code.
`LLM_EFFORT` and `LLM_REFUSAL_FALLBACKS` apply to Claude only.

### Data retention with Claude

The default model, `claude-opus-5-6`, requires 30-day data retention. Organisations with zero data
retention can set `LLM_MODEL=claude-opus-5-5`.

## Review a PR from the command line

```bash
pr-review review https://github.com/owner/repo/pull/123 --no-publish   # report only
pr-review review https://github.com/owner/repo/pull/123                # then asks what to post
```

With `--no-publish`, public PRs work without GitHub credentials (at most 60 requests per hour).

## Use the web interface

```bash
pr-review init                                    # once: adds VAULT_KEY to .env
cd frontend && npm install && npm run build && cd ..
pr-review serve                                   # then open http://127.0.0.1:8000
```

Create an account, add your GitHub token under Settings, and paste a pull request URL. When the
review is ready, untick what you disagree with, then submit or cancel. Reviews use only the token of
the person who started them, never `GITHUB_TOKEN` from `.env`.

For frontend development, run `pr-review serve` and, in `frontend`, `npm run dev`.

**Before putting it on the internet:**

- Serve it over HTTPS through a reverse proxy that sets `X-Forwarded-Proto` and `X-Forwarded-For`, and
  start it with `FORWARDED_ALLOW_IPS` set to the proxy's address. Without that, session cookies are
  not marked `Secure`, and login throttling counts everyone as one client.
- Create your accounts, then set `ACCOUNTS_ALLOW_SIGNUP=false`. Every account spends your LLM quota.
- There is no email verification or password reset, because no mail service is connected.

## Use the API from scripts

```bash
pr-review serve              # or: docker compose up --build (includes the web interface)
```

Set `API_AUTH_TOKEN` and send it as a bearer token.

| Request | Purpose |
|---|---|
| `POST /api/reviews` `{"pr_url": "...", "force": false}` | Start a review, or get the existing one for this commit |
| `GET /api/reviews/{id}` | Status, structured report, timings |
| `GET /api/reviews/{id}/report` | The report as Markdown |
| `POST /api/reviews/{id}/decision` `{"approved": true, "reviewer": "...", "finding_ids": ["..."]}` | Publish all or selected findings, or reject |
| `POST /api/reviews/{id}/resume` | Continue an interrupted review |
| `GET /healthz` | Liveness (no authentication) |

Statuses: `running` → `awaiting_approval` → `publishing` → `published`, or `rejected`, `stale` (the
PR changed or closed), `interrupted` (temporary failure, can be resumed), `failed`.

Interactive API documentation is at `/docs`.

## Configure

All settings are environment variables; `.env.example` has the common ones and
`src/pr_review/config.py` has all of them. Project rules for the style agent come from
`.github/pr-review-guidelines.md`, or else `CONTRIBUTING.md`, on the PR's **base** commit.

## Test and evaluate

```bash
pytest                       # no network or credentials needed
ruff check . && mypy
cd frontend && npm test && npm run typecheck

pr-review eval --case sql_injection              # one case; makes paid LLM calls
pr-review eval --repetitions 3 --judge           # all metrics
pr-review eval --langsmith                       # record as a LangSmith experiment
```

To add an evaluation case, put a TOML file in `src/pr_review/evaluation/cases/`.

## Limits

- One process per data directory. State is in SQLite and reviews run inside the API process. To
  scale out, see "Scaling" in the architecture document.
- Agents see the changed files with surrounding lines, not the whole repository, so they cannot
  judge effects on callers elsewhere.
- Files without a diff from GitHub (binary or very large) are not reviewed. The report lists them.
- Known credential formats are masked before code reaches the LLM. Unusual ones are not.
