# AgentWatch — Implementation Plan

Each phase ends with working code, passing tests, and an updated `PROJECT_STATUS.md`.
A phase is not "done" until its acceptance criteria are met.

---

## Phase 1 — Backend foundation

**Goal:** a running FastAPI service connected to PostgreSQL, with migrations and tests wired up.

Tasks
- `backend/pyproject.toml`: fastapi, uvicorn, sqlalchemy[asyncio], asyncpg, psycopg, alembic, pydantic, pydantic-settings, celery, redis, httpx; dev: pytest, pytest-asyncio, ruff, mypy.
- `app/core/config.py`: `Settings` (pydantic-settings) reading all variables from `.env.example`; fail fast on missing required values in production.
- `app/core/logging.py`: structured logging, request-ID middleware.
- `app/core/errors.py`: domain exception hierarchy + FastAPI exception handlers with a consistent error body.
- `app/db/`: async engine, `async_sessionmaker`, declarative `Base` with naming conventions, `get_db` dependency.
- Alembic configured for async engine and autogenerate from `Base.metadata`.
- `GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (checks DB + Redis).
- `backend/Dockerfile`; `docker-compose.yml` with `postgres`, `redis`, `api` services and healthchecks.
- Test harness: Postgres test database fixture, per-test transaction rollback, async client fixture.

Acceptance
- `docker compose up postgres redis api` → `/api/v1/health/ready` returns 200.
- `alembic upgrade head` runs on an empty DB. `pytest` and `ruff` pass.

---

## Phase 2 — Data model & ingestion API  ✅

> As built: tables came from Phase 1; this phase added `POST /api/v1/ingest/batch` (see `docs/SDK_WIRE_FORMAT.md`, "Backend implementation notes"). Rate limiting is deferred to Phase 10.

**Goal:** telemetry can be sent to the backend and is persisted correctly.

Tables (Alembic revision)
- `projects` (id UUID, name, slug unique, description, is_demo, created_at)
- `api_keys` (id, project_id FK, name, key_prefix, key_hash, created_at, last_used_at, revoked_at)
- `traces` (id, project_id, external_trace_id unique per project, name, status, started_at, ended_at, duration_ms, total_input_tokens, total_output_tokens, total_cost_usd nullable, user_id/session_id optional, tags JSONB, metadata JSONB, input/output text (truncated), error_count)
- `spans` (id, trace_id FK, project_id, external_span_id, parent_span_id, name, kind enum, status enum, started_at, ended_at, duration_ms, model, provider, input_tokens, output_tokens, cost_usd nullable, input/output (truncated), attributes JSONB, error_type, error_message, error_stack)
- Indexes: (project_id, started_at DESC) on traces/spans, (trace_id), (project_id, status), (project_id, model).

Endpoints
- `POST /api/v1/projects`, `GET /api/v1/projects`, `GET /api/v1/projects/{id}`.
- `POST /api/v1/projects/{id}/api-keys` (returns the raw key once), `GET` (list, prefix only), `DELETE` (revoke).
- `POST /api/v1/ingest/batch` — **must implement the contract in `docs/SDK_WIRE_FORMAT.md`** (already implemented by the SDK): auth via `X-AgentWatch-Key`; body: `{sdk, project, environment, traces[], spans[]}`; formerly described as: list of spans (max N per batch, max payload size). Idempotent on `(project_id, external_span_id)`. Trace rows created/updated from their spans; trace aggregates (duration, tokens, status, error_count) recomputed in the same transaction.

Validation & errors
- Reject end < start, unknown kind/status, oversized fields (truncate large inputs/outputs with a `truncated` flag), batch too large (413), bad key (401), revoked key (401).
- Partial acceptance: invalid spans reported per-index; valid ones persisted.

Tests
- API key hashing/verification; ingestion happy path; idempotent re-send; parent/child linking; trace aggregate recomputation; each validation failure; auth failures.

---

## Phase 3 — Python SDK core  ✅ (delivered with a class-based API; see `sdk/README.md`)

> As built: `AgentWatch` client + `watch.trace()` / `trace.span()` context managers and `@watch.traced` / `@watch.spanned` decorators instead of the module-level `init()` API sketched below; tests run against a local fake HTTP server because the ingest endpoint does not exist until Phase 2.

**Goal:** a developer can `pip install -e sdk` and send real traces.

Package `sdk/agentwatch/`
- `config.py` — `init(api_key, endpoint, project, environment, sample_rate, enabled, flush_interval, max_batch_size, max_queue_size)`; env-var fallbacks (`AGENTWATCH_API_KEY`, `AGENTWATCH_ENDPOINT`).
- `context.py` — current trace/span via `contextvars`.
- `span.py` — `Span` object: timing (`time.perf_counter` + wall clock), status, attributes, `record_usage(model, input_tokens, output_tokens)`, `record_error(exc)`, input/output capture with size limits.
- `decorators.py` — `@trace(...)` and `@span(kind=...)` for sync **and** async functions; exceptions recorded and re-raised unchanged.
- `context managers` — `with agentwatch.start_span("name", kind="tool") as s:`.
- `exporters/http.py` — bounded in-memory queue, background daemon thread flushing batches, retry with backoff on 5xx/network errors, drop + warn when queue is full, `flush()` and `atexit` shutdown.
- `exporters/console.py` — debug exporter.
- `integrations/` (optional extras): thin wrappers for Anthropic and OpenAI clients that auto-create LLM spans with model and token usage.
- `pyproject.toml` with extras `[anthropic]`, `[openai]`, `[dev]`.

Tests
- Nested spans get correct parent IDs (sync, async, threads).
- Exceptions in user code are re-raised and recorded; exporter failures never raise.
- Batching/flush behaviour with a fake transport. Sampling.
- An integration test that runs the SDK against the real backend (Docker).

Examples: `sdk/examples/simple_agent.py` (no external LLM needed; uses a stub LLM clearly marked as such) and `sdk/examples/anthropic_agent.py`.

---

## Phase 4 — Token & cost tracking  ✅ (built before Phase 2; ingestion must call `price_span` — see PROJECT_STATUS.md)

> As built: no seed prices are bundled (operators/projects enter them; `python -m app.cli load-pricing`), prices are versioned/append-only with project overrides, and metrics APIs live under `/projects/{id}/metrics/*`.

**Goal:** accurate, auditable cost estimates.

- `model_pricing` table: provider, model (+ optional pattern for versioned names), input_price_per_mtok, output_price_per_mtok, currency, effective_from, effective_to, source_note.
- Seed migration / command with an initial pricing list; documented as needing periodic review. Admin endpoints to list/add/update prices.
- `services/cost.py`: resolve price by model + span timestamp; cost = tokens × price / 1e6; `NULL` when no price matches.
- Ingestion uses it; a `recalculate-costs` maintenance command re-prices historic spans when a price entry is added.
- Tests: exact arithmetic with `Decimal`, effective-date selection, unknown model → NULL, trace total ignores NULLs but flags "partial cost".

---

## Phase 5 — Query APIs  ✅

All endpoints require a dashboard JWT; data is scoped to projects the caller owns (other users' projects and traces return 404, identical to missing ones).

- `GET /api/v1/projects/{id}/traces` — filters: `from`/`to`, `status` (repeatable), `name` (substring), `agent_id`, `model`, `min_duration_ms`/`max_duration_ms`, `has_error`, `user_id`, `session_id`, `tag` (`key` or `key:value`, repeatable); `sort` = `started_at | duration_ms | cost | error_count | name`, `order`; **keyset cursor pagination** (`cursor`/`next_cursor`, `limit` ≤ 100, optional `include_total`). Items include tokens, estimated cost, error count, span count, models and cost-coverage flags.
- `GET /api/v1/traces/{id}` — trace with its span tree (pre-order list with `depth`/`parent_span_id`/`offset_ms`), per-span usage, estimated vs reported cost, pricing version, errors, and evaluations (empty until Phase 7).
- `GET /api/v1/projects/{id}/spans` — filters: kind, status, name, model, trace_id, duration, time range; same sort/cursor scheme.
- `GET /api/v1/projects/{id}/errors` — error log grouped by fingerprint (type + normalised message): count, affected traces, first/last seen, sample message and up to 5 recent trace IDs; filters `from`/`to`/`error_type`/`q`; sort `last_seen | first_seen | count`. `GET …/errors/{fingerprint}` lists occurrences with stack traces.
- Migration `0003` adds the supporting indexes (status/duration/kind/model/fingerprint and a GIN index for tag filters).
- Tests: every filter, sorting incl. NULLs-last and tie-breaks, pagination stability (including new data arriving mid-walk), tree construction (orphans, cycles, truncation), error grouping, validation, auth/isolation, constant query count, and planner index usage.

---

## Phase 6 — Analytics APIs  ✅

All values are SQL aggregates over stored data (no caches, nothing hardcoded); `null` = unknown, never a fabricated 0. All endpoints take `from`/`to` (timezone required, default last 7 days, max 366 days) and are scoped to projects the caller owns (others → 404).

- `GET /projects/{id}/analytics/summary` — trace counts (total/success/error/running) and success rate, span errors, trace latency (avg/p50/p95/p99/max, measured not summed), tokens, estimated and provider-reported cost, `unknown_cost_spans`, and average quality for the four allowed dimensions.
- `GET …/analytics/timeseries?metric=&interval=` — metrics `traces | errors | success_rate | latency_p95 | tokens | cost`, intervals `hour | day | week` (UTC, ISO weeks); every bucket in the window is returned (counts 0, others null when empty); > 1000 buckets → 400.
- `GET …/analytics/breakdown?by=model|span_name|tool|status` — count, errors/error rate, latency, tokens, cost (estimated/reported), unpriced and no-usage span counts per group. `tool` covers tool and API spans (call count, latency, failure rate).
- `GET …/analytics/quality` — average score per dimension overall, over time (only buckets with evaluations) and per model; only completed, scored evaluations count; timed by the evaluated span/trace.
- Tests seed known rows and assert exact aggregates incl. percentiles, empty windows, gaps, validation, auth/isolation and index use.

---

## Phase 7 — Background worker & quality evaluation  ✅

**Allowed dimensions only:** `relevance`, `clarity`, `completeness`, `instruction_following`.
No hallucination/groundedness/faithfulness/factual-verification/unsupported-claim logic of any kind.

- **Off by default** (`EVALUATION_ENABLED=false`): no runs, no messages, no scores. Enabling requires `EVALUATOR_MODEL` and `EVALUATOR_API_KEY` (startup fails otherwise).
- `evaluation/base.py`: `JudgeProvider` and `Evaluator` protocols; `evaluation/gemini.py`: Gemini `generateContent` provider (httpx, key in header, JSON-constrained output); `evaluation/llm_judge.py`: provider-agnostic judge (fenced, JSON-encoded untrusted text, strict Pydantic parsing, 1–5 → 0–1); `evaluation/factory.py` builds it from settings.
- `evaluation_runs` table (migration `0004`): durable outbox + paid-call ledger, unique per (span, evaluator_version); `attempts ≤ max_attempts` enforced by a CHECK.
- Ingestion creates pending runs for eligible LLM spans in its own transaction (deterministic sampling via `EVALUATION_SAMPLE_RATE`) and enqueues them best-effort after the response; a beat sweeper re-sends undelivered or abandoned runs.
- `workers/celery_app.py` + `workers/tasks.py`: `agentwatch.evaluate_run` (rate limited, acks late, retries with backoff bounded by the DB attempt cap) and `agentwatch.dispatch_pending_evaluations` (beat, every 60 s). Logic in `services/evaluation_runner.py`.
- Endpoints: `POST /api/v1/spans/{id}/evaluate` (manual trigger; 409 when disabled), `GET /api/v1/spans/{id}/evaluations`; scores appear in trace detail and `/analytics/quality`.
- Docker Compose: `worker` and `beat` services.
- User feedback (optional) intentionally skipped.

---

## Phase 8 — Frontend foundation  ✅ (React Router 7 instead of 6 for security fixes; see PROJECT_STATUS.md)

- Vite + React + TypeScript (strict), Tailwind, React Router, TanStack Query, Recharts, ESLint/Prettier, Vitest.
- `src/api/client.ts` (base URL from `VITE_API_BASE_URL`, error normalization), typed endpoint modules.
- Auth integration: login, registration, current user (`/auth/me`), access-token storage and expiry, route guards, logout on 401.
- App shell: sidebar navigation, project switcher, global time-range picker (in URL query params).
- Shared components: KPI card, chart wrappers, data table with pagination, status badge, loading/empty/error states.
- `frontend/Dockerfile` (multi-stage build served by nginx).

---

## Phase 9 — Dashboard pages  ✅ (needed two additive analytics APIs; see PROJECT_STATUS.md)

- **Overview:** KPIs (traces, success rate, p95 latency, tokens, cost, avg quality) + time-series charts.
- **Traces:** filterable list; **Trace detail:** span tree / waterfall timeline, per-span inputs/outputs, tokens, cost, errors, quality scores.
- **Tools & APIs:** per-tool call counts, latency, failure rate.
- **Models & Cost:** cost and tokens by model over time; unknown-price models flagged.
- **Errors:** grouped errors with drill-down to traces.
- **Quality:** the four dimensions over time and by model; low-score list.
- **Settings:** projects, API keys (create/revoke, show once), model pricing.
- Component tests for logic-heavy pieces (span tree, filters, formatters).

---

## Phase 10 — Auth & hardening  ✅ (owner and read-only viewer roles; see PROJECT_STATUS.md)

- Dashboard users (email + password, argon2 hash), JWT access/refresh, project membership; all non-ingest endpoints require auth.
- Rate limiting on ingestion (Redis), request-size limits, CORS lock-down.
- Data retention: configurable per project; Celery beat job deletes old spans/traces.
- Optional PII redaction hooks in the SDK.
- Security review of the full codebase.

---

## Phase 11 — Deployment polish  ✅

- Complete `docker-compose.yml`: postgres, redis, api (runs migrations on start), worker, beat, frontend; healthchecks, volumes, `.env` usage.
- `scripts/seed_demo_data.py` — **demo-only**, explicit opt-in, generates data by actually running the SDK against the API (so analytics are still computed from ingested data), records tagged `[DEMO]`.
- CI (GitHub Actions): lint, type check, backend + SDK + frontend tests, Docker build.
- End-to-end test: compose up → SDK sends traces → API returns them → analytics reflect them.
- Final README: setup, SDK guide, API reference link (FastAPI OpenAPI docs), architecture diagram.
