# Telegram Channel Agent

Python service and small admin UI for discovering technical articles from curated RSS/Atom feeds, filtering them with an OpenAI-compatible LLM provider, summarizing accepted articles, and publishing the summaries to a Telegram channel.

## What It Runs

- Backend: FastAPI service with `/healthz`, `/readyz`, and authenticated `/admin/*` endpoints.
- Scheduler: in-process loop that runs the article pipeline every `SCHEDULE_INTERVAL_HOURS`.
- Storage: Postgres via SQLAlchemy and Alembic migrations.
- AI provider: OpenAI-compatible chat and embedding APIs, defaulting to OpenRouter.
- Publisher: Telegram Bot API.
- Admin UI: Next.js app for service status, logs, manual pipeline runs, and manual article publishing.

## Architecture

Each pipeline run walks every enabled feed and pushes each entry through
a cheapest-first filter chain, so paid LLM calls only happen for articles
that survive the free checks:

```
feeds → parse → freshness → URL/title dedupe → keyword rule gate
      → embedding dedupe → LLM relevance judge → LLM summary → Telegram
```

Module map (`src/telbot_agent/`):

| Module | Responsibility |
| --- | --- |
| `main.py` | Composition root: wires settings, DB, LLM and Telegram clients, FastAPI app, and the scheduler thread. |
| `agent.py` | Pipeline orchestrator plus the protocols (fetcher, AI, publisher, repository) its dependencies implement. |
| `scheduler.py` | In-process interval loop that triggers pipeline runs. |
| `config.py` | Environment-driven `Settings` and YAML loaders for feeds, audience, keywords, and prompts. |
| `feed_parser.py` | RSS/Atom XML parsing into normalized feed entries. |
| `extractor.py` | Article-page HTML metadata and text extraction with fallbacks. |
| `freshness.py` | Publication-recency window check. |
| `url_utils.py` | URL/title normalization and stable hashing used as dedupe keys. |
| `dedupe.py` | Near-duplicate detection via URL/title hashes and embedding cosine similarity. |
| `relevance.py` | Keyword rule gate, relevance-judge prompt building/parsing, untrusted-text sanitization. |
| `summary.py` | Summary prompt building and Telegram message formatting. |
| `llm_provider.py` | HTTP client for OpenAI-compatible chat and embedding APIs. |
| `telegram.py` | Telegram Bot API client with rate-limit retry handling. |
| `models.py` | SQLAlchemy ORM tables: feed sources, articles, embeddings, summaries, Telegram posts. |
| `repository.py` | SQLAlchemy implementation of the agent's repository protocol. |
| `db.py` | Engine/session helpers and the database health check. |
| `health.py` | FastAPI app: `/healthz`, `/readyz`, and authenticated `/admin/*` routes. |
| `admin.py` | Admin service: status, logs, manual pipeline runs, manual publishing. |
| `observability.py` | Structured event logging with secret sanitization. |

## Local Setup

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

Edit `.env` before starting the app. Keep real values out of git.

Run the full stack with Docker Compose:

```bash
docker compose up --build
```

Default local URLs:

- Backend health: `http://127.0.0.1:8090/healthz`
- Backend readiness: `http://127.0.0.1:8090/readyz`
- Admin UI: `http://127.0.0.1:8091`

Apply database migrations when running outside the app lifecycle:

```bash
alembic upgrade head
```

## Configuration

Runtime configuration is environment-driven. The committed `.env.example` contains placeholders only.

| Variable | Purpose |
| --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Local Compose Postgres settings. |
| `DATABASE_URL` | SQLAlchemy database URL used by the backend and Alembic. |
| `LLM_PROVIDER_API_KEY` | Default LLM provider API key. |
| `LLM_PROVIDER_BASE_URL` | Default OpenAI-compatible provider base URL. |
| `LLM_PROVIDER_SUMMARY_MODEL` | Model used for final summaries. |
| `LLM_PROVIDER_RELEVANCE_MODEL` | Model used to judge article relevance. |
| `LLM_PROVIDER_EMBEDDING_MODEL` | Embedding model used for dedupe. |
| `LLM_PROVIDER_SUMMARY_API_KEY`, `LLM_PROVIDER_SUMMARY_BASE_URL` | Optional summary-specific provider override. |
| `LLM_PROVIDER_RELEVANCE_API_KEY`, `LLM_PROVIDER_RELEVANCE_BASE_URL` | Optional relevance-specific provider override. |
| `LLM_PROVIDER_EMBEDDING_API_KEY`, `LLM_PROVIDER_EMBEDDING_BASE_URL` | Optional embedding-specific provider override. |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token. |
| `TELEGRAM_CHANNEL_ID` | Telegram channel or chat ID. |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | HTTP Basic Auth credentials for the admin UI and backend admin API. |
| `APP_BASE_URL` | Public backend base URL sent to the LLM provider as `HTTP-Referer`. |
| `SCHEDULE_INTERVAL_HOURS` | Scheduler interval, default `3`. |
| `MAX_POSTS_PER_RUN` | Maximum published articles per pipeline run, default `5`. |
| `RELEVANCE_MODE` | Prompt mode for relevance checks, default `balanced`. |
| `FEEDS_PATH` | Feed allowlist config path, default `config/feeds.yaml`. |
| `AUDIENCE_PATH` | Audience and focus config path, default `config/audience.yaml`. |
| `KEYWORDS_PATH` | Rule-gate keyword config path, default `config/keywords.yaml`. |
| `SUMMARY_PROMPT_PATH` | Summarizer prompt config path, default `config/prompts/summarizer.yaml`. |
| `RELEVANCE_PROMPT_PATH` | Relevance prompt config path, default `config/prompts/relevance.yaml`. |

## Feeds, Audience, Keywords, And Prompts

Runtime editorial configuration is split by purpose:

- `config/feeds.yaml` lists feed URLs, categories, priorities, limits, and enabled/disabled state.
- `config/audience.yaml` defines who the summaries are written for and the subjects the relevance judge should accept.
- `config/keywords.yaml` defines cheap pre-filter keywords and excluded patterns before LLM calls.
- `config/prompts/summarizer.yaml` defines the summarizer system/user prompt templates and stored prompt version.
- `config/prompts/relevance.yaml` defines the relevance judge system/user prompt templates and fallback focus text.

These configs are baked into the Docker image, so changes take effect on the next image rebuild/deploy.

## Admin UI

The Compose stack runs the admin UI on port `8091`. The UI is protected by the same `ADMIN_USERNAME` and `ADMIN_PASSWORD` used for the backend `/admin/*` endpoints. It proxies admin calls to the backend service inside Compose.

For frontend-only development:

```bash
cd admin-ui
npm install
npm run dev
```

Set `BACKEND_URL` if the backend is not available at `http://localhost:8090`.

## Deployment

Pull requests run lint (`ruff`) and tests through `.github/workflows/ci.yml`.
On `main`, GitHub Actions runs tests, then deploys over SSH. The deploy job:

1. Connects to the server with `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, and optional `DEPLOY_PORT`.
2. Changes into `DEPLOY_PATH` if set as a GitHub Actions variable, otherwise `/opt/tel-bot`.
3. Fetches the same GitHub repository that triggered the workflow.
4. Builds and restarts Docker Compose on the server.
5. Waits for local `/readyz` on `127.0.0.1:8090`.
6. Optionally runs an external smoke check with `DEPLOY_HEALTH_URL`.

Server-side production secrets belong in the uncommitted `.env` file in the deploy directory.

## Verification

```bash
PYTHONPATH=src pytest -q
python3 -m compileall src tests
docker compose config
PYTHONPATH=src alembic upgrade head --sql
```

The admin UI can be checked separately with:

```bash
cd admin-ui
npm run build
```

## Secret Hygiene

- `.env` and `.env.*` are ignored; only `.env.example` should be committed.
- `.codebase-memory/` is ignored because it can contain local graph artifacts and absolute paths.
- The deploy workflow references GitHub Secrets and the triggering repository instead of committing deploy credentials or a personal repository URL.
- Telegram transport errors are sanitized so the bot token is not copied into pipeline failure text.

## License

Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE): free for
personal and other noncommercial use, including changes and redistribution.
Commercial use or selling the software is not permitted.
