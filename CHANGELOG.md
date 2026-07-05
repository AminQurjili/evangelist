# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-07-06

Initial public release.

### Added

- Article pipeline: fetches curated RSS/Atom feeds and pushes each entry
  through a cheapest-first filter chain — freshness window, URL/title
  dedupe, keyword rule gate, embedding near-duplicate detection, and an
  LLM relevance judge — before summarizing and publishing.
- LLM integration via OpenAI-compatible chat and embedding APIs
  (OpenRouter by default), with optional per-stage provider overrides
  for summary, relevance, and embedding calls.
- Telegram publishing through the Bot API with rate-limit retries and
  crash-safe protection against double-posting.
- FastAPI backend with `/healthz`, `/readyz`, and authenticated
  `/admin/*` endpoints; in-process scheduler for recurring runs.
- Next.js admin UI for service status, logs, manual pipeline runs, and
  manual article publishing.
- Postgres storage via SQLAlchemy with Alembic migrations.
- Editorial configuration split into YAML files for feeds, audience,
  keywords, and prompt templates.
- Docker Compose stack, CI workflow (ruff + pytest on pull requests),
  and an SSH deploy workflow.
- PolyForm Noncommercial 1.0.0 license: free for personal and other
  noncommercial use; commercial use and resale are not permitted.

[0.1.0]: https://github.com/AminQurjili/evangelist/releases/tag/v0.1.0
