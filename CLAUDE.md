# CLAUDE.md — AgentWatch

Guidance for Claude (and humans) working in this repository. Read this first, then
`PROJECT_STATUS.md` to see which phase is active, then `docs/IMPLEMENTATION_PLAN.md`
for the detailed task list of that phase.

## What AgentWatch is

An observability and monitoring platform for AI agents. Developers instrument their
application with the `agentwatch` Python SDK; the SDK sends traces and spans to the
AgentWatch backend; the web dashboard shows latency, tokens, cost, errors, success
rates and response-quality scores computed from **real, persisted data**.

## Architecture

```
 ┌──────────────────────┐   HTTPS + API key    ┌──────────────────────────┐
 │ User's AI app        │  batched JSON spans  │ FastAPI backend (api)    │
 │  + agentwatch SDK    ├─────────────────────►│  /api/v1/ingest          │
 └──────────────────────┘                      │  /api/v1/traces, ...     │
                                               │  /api/v1/analytics       │
 ┌──────────────────────┐   REST (JSON)        │                          │
 │ React dashboard      ├─────────────────────►│                          │
 │ (Vite + TS + TW)     │                      └───────┬──────────┬───────┘
 └──────────────────────┘                              │          │ enqueue
                                                       ▼          ▼
                                             ┌──────────────┐  ┌────────┐
                                             │ PostgreSQL   │  │ Redis  │
                                             │ (SQLAlchemy, │  └───┬────┘
                                             │  Alembic)    │      │
                                             └──────▲───────┘      ▼
                                                    │      ┌────────────────┐
                                                    └──────┤ Celery worker  │
                                                           │ (evaluations,  │
                                                           │  rollups)      │
                                                           └────────────────┘
```

### Components

| Path | Component | Responsibility |
|------|-----------|----------------|
| `backend/app/api/v1/routes/` | HTTP layer | Request parsing, auth dependencies, response models. **No business logic.** |
| `backend/app/schemas/` | Pydantic schemas | Request/response contracts (v2 models). |
| `backend/app/services/` | Service layer | Business logic: ingestion, cost calculation, queries, analytics aggregation. |
| `backend/app/models/` | SQLAlchemy ORM | Database tables (SQLAlchemy 2.0 typed `Mapped[]` style). |
| `backend/app/db/` | DB plumbing | Engine, session factory, base class, seed helpers. |
| `backend/app/core/` | Cross-cutting | Settings (pydantic-settings), logging, security (API-key hashing), errors. |
| `backend/app/evaluation/` | Quality evaluation | Evaluator interface + LLM-judge implementation for the 4 allowed dimensions. |
| `backend/app/workers/` | Background jobs | Celery app and tasks (evaluation, periodic rollups). |
| `backend/alembic/` | Migrations | All schema changes go through Alembic revisions. |
| `sdk/agentwatch/` | Python SDK | Tracing API, context propagation, batching exporter, optional LLM-client integrations. |
| `frontend/src/` | Dashboard | React + TypeScript + Tailwind + Recharts. |

### Core domain model

- **Project** — a monitored application. Owns API keys and all telemetry.
- **ApiKey** — project-scoped ingestion key. Stored **hashed** (only a prefix is kept in clear).
- **Trace** — one end-to-end agent execution (e.g. one user request). Has status, start/end, total latency, aggregated tokens and cost.
- **Span** — a unit of work inside a trace, forming a tree via `parent_span_id`. `kind` ∈ `agent | llm | tool | api | chain | other`. Holds timing, status, model, input/output tokens, estimated cost, inputs/outputs (size-limited), attributes (JSONB), and error info.
- **ModelPricing** — per-model price per 1M input/output tokens, with `effective_from` so historical costs stay correct when prices change.
- **Evaluation** — quality scores for an LLM span or trace output: one row per (target, dimension), with score, rationale, evaluator name/version.

### Request flow (ingestion)

1. SDK buffers finished spans in memory and flushes them in batches from a background thread.
2. `POST /api/v1/ingest/batch` with header `X-AgentWatch-Key`.
3. Backend authenticates the key → validates payload with Pydantic → upserts traces and inserts spans in one transaction → computes cost from `ModelPricing` → returns 202 with accepted/rejected counts.
4. Eligible LLM spans are enqueued to Celery for quality evaluation.

## Non-negotiable rules

1. **No fabricated analytics.** Every number in the dashboard must come from a database query over ingested data. Never hardcode chart data, KPIs or "example" metrics in production code paths.
2. **Mock / seed data must be labelled.** Seed scripts live in `scripts/` or `backend/app/db/seed_*.py`, are named `*_dev_*`/`*demo*`, only run on explicit command, and the records they create are tagged (e.g. project name prefixed `[DEMO]` and `is_demo=true`). They must never run automatically in production.
3. **Quality evaluation dimensions are exactly:** `relevance`, `clarity`, `completeness`, `instruction_following`. Enforce this with an enum at the schema and DB level.
   **Do NOT implement** hallucination detection, groundedness, faithfulness, factual verification, or unsupported-claim detection — not as dimensions, prompts, heuristics, fields, or UI labels.
4. **Unknown cost is null, not zero.** If a model has no pricing entry, store `estimated_cost_usd = NULL` (with `cost_status`) and surface "unknown" in the UI. Never guess a price. Likewise missing token usage is NULL (unavailable), never 0; estimated cost (`estimated_cost_usd`) and provider-reported cost (`reported_cost_usd`) are separate fields.
5. **Secrets only via environment variables.** No credentials in code, tests, fixtures or Docker files. `.env` is git-ignored; `.env.example` documents every variable.
6. **The SDK must never break the host application.** All SDK errors are caught and logged; network failures drop or retry spans without raising into user code. Instrumentation overhead must stay small and non-blocking.
7. **All schema changes via Alembic.** Never use `Base.metadata.create_all()` outside tests.
8. **Don't skip steps.** Implement the phase fully (code + tests + docs) before moving on, and update `PROJECT_STATUS.md` at the end of every phase.

## Coding standards

### Python (backend + SDK)
- Python **3.11+**, full type hints, `from __future__ import annotations` where useful.
- Formatting/linting: **ruff** (lint + format). Type checking: **mypy** (strict for the SDK).
- FastAPI with **async** route handlers; SQLAlchemy 2.0 async engine (`asyncpg`) for the API. Celery workers use a sync session.
- Pydantic v2 models; separate `Create` / `Read` / `Update` schemas. Never return ORM objects directly.
- Dependency injection for DB sessions, settings and auth (`Depends`).
- Raise domain exceptions from services (`app/core/errors.py`); translate to HTTP responses in exception handlers. Consistent error body: `{"error": {"code": str, "message": str, "details": ...}}`.
- Structured logging (JSON in production); never log secrets, API keys, or full prompt bodies at INFO level.
- Times are stored in UTC (`timestamptz`); durations in milliseconds (float).
- Money stored as `Numeric(18, 8)` in USD.
- Pagination: cursor or `limit/offset` with an enforced max `limit`.

### SDK specifics
- Zero required heavy dependencies (only `httpx` or stdlib). LLM-client integrations are optional extras.
- Public API is small and stable: `AgentWatch(api_key, endpoint, ...)` client with `watch.trace(name)` / `trace.span(name, kind=...)` (usable with `with` and `async with`), `watch.span(name)`, decorators `@watch.traced` / `@watch.spanned`, `watch.flush()`, `watch.shutdown()`, `watch.stats()`. Full reference: `sdk/README.md`.
- Context propagation via `contextvars` (works across `await`/asyncio tasks; plain threads need `copy_context()`).
- Wire format with the backend: `docs/SDK_WIRE_FORMAT.md`. Change it in both places at once and bump the SDK/backend together.
- Never call `urllib.request.getproxies()`/create an `httpx.Client` with `trust_env=True` after a possible fork: on macOS it segfaults the child. `HttpTransport` resolves proxy/CA settings once in the constructor; keep it that way.

### TypeScript (frontend)
- Strict TypeScript, no `any` without justification. Functional components + hooks.
- API types in `src/types/` mirror backend response schemas; all HTTP calls go through `src/api/`.
- Data fetching with TanStack Query; loading, empty and error states are mandatory for every view.
- Tailwind for styling; Recharts for charts. Empty states say "No data yet", never fake numbers.

### Testing
- Backend: **pytest** + `pytest-asyncio` + `httpx.AsyncClient`. Integration tests run against a real PostgreSQL (Docker / testcontainers), not SQLite.
- SDK: pytest with a fake transport; verify no exceptions leak to user code.
- Frontend: Vitest + React Testing Library for components with logic.
- Every new endpoint, service function and evaluation path gets tests. Bug fixes get a regression test.

### Git
- Small, focused commits with imperative messages (`Add span ingestion endpoint`).
- Never commit `.env`, keys, or generated build output.

## Common commands (filled in as phases land)

```bash
# Full stack
docker compose up --build

# Backend (local)
cd backend && uvicorn app.main:app --reload
cd backend && alembic upgrade head
cd backend && pytest

# Background worker (quality evaluation; does nothing unless EVALUATION_ENABLED=true)
cd backend && celery -A app.workers.celery_app worker -Q evaluations -l info
cd backend && celery -A app.workers.celery_app beat -l info   # exactly one instance

# SDK
cd sdk && pip install -e ".[dev]" && pytest

# Frontend
cd frontend && npm install && npm run dev

# End to end (builds a throwaway Compose stack, then removes it)
e2e/run.sh

# Demo data (opt-in; needs a running API)
sdk/.venv/bin/python scripts/seed_demo_data.py --create-demo-data
```
