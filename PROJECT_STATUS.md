# AgentWatch — Project Status

Last updated: 2026-12-07 (Phase 11 deployment polish added)

Legend: ✅ done · 🔄 in progress · ⏳ pending

| # | Phase | Status |
|---|-------|--------|
| 0 | Project setup: docs, folder structure, plan | ✅ |
| 1 | Backend foundation: FastAPI app, config, DB, Alembic, all models, auth (register/login/JWT), projects, agents, API keys, health, Docker | ✅ |
| 2 | Telemetry ingestion API (`/ingest/batch` per `docs/SDK_WIRE_FORMAT.md`, trace/span upsert, API-key auth on ingest) | ✅ |
| 3 | Python SDK core (tracing, context propagation, batching exporter) | ✅ |
| 4 | Token & cost tracking: provider usage extraction, latency, versioned pricing, cost estimates, metrics APIs | ✅ |
| 5 | Query APIs (trace list/detail, filters, error log) | ✅ |
| 6 | Analytics APIs (aggregations over real data) | ✅ |
| 7 | Background worker & quality evaluation (4 dimensions) | ✅ |
| 8 | Frontend foundation (Vite, Tailwind, routing, API client, auth) | ✅ |
| 9 | Dashboard pages | ✅ |
| 10 | Hardening (rate limiting, retention, refresh tokens, security review) | ✅ |
| 11 | Full Docker Compose (worker, frontend), CI, end-to-end test, final docs | ✅ |

## Phase 1 — completed (2026-12-07)

### What was built (`backend/`)
- **App structure:** `app/{api,core,db,models,schemas,services}`; routes are thin, logic lives in `services/`. App factory in `app/main.py` (CORS, `X-Request-ID`, consistent error envelope `{"error": {code, message, details}}`).
- **Config:** `pydantic-settings`; everything from env vars. `SECRET_KEY` is required (≥ 32 chars) — the app refuses to start without it. DB URL from `DATABASE_URL` or `POSTGRES_*`.
- **Database:** async SQLAlchemy 2.0 + asyncpg; Alembic (async env) with migration `0001_initial_schema`. `alembic check` confirms models and migration agree.
- **Models / tables (10):** `users`, `projects`, `api_keys`, `agents`, `traces`, `spans`, `telemetry_events`, `evaluations`, `model_pricing`, `errors`.
  - `evaluations.dimension` is a CHECK-constrained enum of exactly `relevance | clarity | completeness | instruction_following` (the DB rejects anything else); score constrained to 0–1.
  - Costs are nullable (`NULL` = unknown price, never a guessed 0).
- **Auth:** register / login / `GET /auth/me`. Passwords hashed with **argon2id**; emails stored lower-cased (case-insensitive uniqueness); login errors are identical for unknown email vs wrong password (with a dummy hash verify to even out timing). **JWT** access tokens (HS256, `exp`/`iat`/`sub`/`type` required; expired, tampered, `alg=none` and wrong-type tokens rejected). Tokens for deleted/inactive users are rejected.
- **Projects:** create / list (paginated) / get / patch / delete (DB-level cascade to all child rows). Name unique per owner.
- **Agents:** register / list / get / patch / delete, nested under a project. Name unique per project.
- **API keys:** `aw_…` keys (256-bit random). Raw key returned **once** at creation; only a SHA-256 hash + display prefix are stored. `POST …/revoke` is idempotent; revoked keys stay listed for audit. `authenticate_api_key()` service exists (and is tested) for the ingestion phase.
- **Isolation:** every project/agent/key route resolves the project through the authenticated owner; another user's resources return **404** (indistinguishable from nonexistent).
- **Health:** `GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (real DB `SELECT 1` + Redis ping; 503 if either fails, Redis "skipped" if not configured).
- **Docker:** `backend/Dockerfile` (non-root; runs `alembic upgrade head` then uvicorn) and root `docker-compose.yml` (postgres, redis, api, with healthchecks). The API image builds; the full Compose stack was **not** started end-to-end yet.

### Endpoints (all under `/api/v1`)
| Area | Endpoints |
|------|-----------|
| Auth | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` |
| Projects | `POST/GET /projects`, `GET/PATCH/DELETE /projects/{id}` |
| Agents | `POST/GET /projects/{id}/agents`, `GET/PATCH/DELETE /projects/{id}/agents/{agent_id}` |
| API keys | `POST/GET /projects/{id}/api-keys`, `POST /projects/{id}/api-keys/{key_id}/revoke` |
| Health | `GET /health`, `GET /health/ready` |

### Test results
- `pytest`: **69 passed** (~7 s) against a real PostgreSQL 16 (schema built by running the Alembic migrations) and a real Redis.
- Coverage by area: security/JWT/config (unit), auth, projects, agents, API keys (hashing, one-time reveal, revocation, `last_used_at`), cross-user isolation (every foreign access → 404 and nothing is modified), health (incl. 503 paths), DB constraints (allowed dimensions only, score range, uniqueness, token check, cascades, unknown cost stays NULL), migration drift check and downgrade/upgrade round-trip.
- `ruff check` clean; `mypy app` clean (38 files).
- Manual smoke test against a running uvicorn: health, ready, register, login, create project all OK (smoke user removed afterwards).

### Running it locally
```bash
# Dev services used during this phase (ports chosen to avoid clashing with local installs)
docker run -d --name agentwatch-pg -e POSTGRES_USER=agentwatch -e POSTGRES_PASSWORD=agentwatch_dev \
  -e POSTGRES_DB=agentwatch -p 5433:5432 postgres:16-alpine
docker run -d --name agentwatch-redis -p 6380:6379 redis:7-alpine

cd backend && python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
# .env at repo root (git-ignored) supplies SECRET_KEY, POSTGRES_*, REDIS_URL — see .env.example
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload     # docs at http://localhost:8000/docs
.venv/bin/pytest                            # creates/drops the `agentwatch_test` database
```
Tests use `TEST_DATABASE_URL` / `TEST_REDIS_URL` (defaults match the containers above) and refuse to run unless the database name ends in `_test`.

### Notes / decisions
- Access tokens only for now; refresh tokens moved to the hardening phase (Phase 10).
- Telemetry tables (`traces`, `spans`, `telemetry_events`, `evaluations`, `errors`, `model_pricing`) exist and are constraint-tested but have no endpoints yet; `model_pricing` is empty (no seed prices until Phase 4).
- The dashboard has no data source yet, and no analytics or demo data exist anywhere.
- Python 3.12 is used (the system default `python3` here is 3.15, which the dependencies don't target).

## Phase 3 — Python SDK (completed 2026-12-07)

Built out of order (before Phase 2) at the user's request. Because the backend has no ingestion
endpoint yet, the SDK was verified against a real local HTTP server that follows the wire
contract in [docs/SDK_WIRE_FORMAT.md](docs/SDK_WIRE_FORMAT.md). **Phase 2 must implement that
contract**; it has not been tested against the real backend.

### What was built (`sdk/`, package `agentwatch`)
- **Client:** `AgentWatch(api_key, endpoint, project=, environment=, metadata=, ...)`; settings also from `AGENTWATCH_*` env vars. Invalid config raises `AgentWatchConfigError` at construction listing every problem (the only exception the SDK ever raises).
- **Traces and spans:** `watch.trace(name)` / `trace.span(name, kind=)` as `with` **and** `async with`; manual `start()`/`end()`; `watch.span()` helper and `@watch.traced` / `@watch.spanned` decorators (sync + async). Spans nest automatically via `contextvars` (works across `await`, `gather`, `to_thread`; plain threads need `copy_context()`).
- **Captured:** trace ID, span ID, parent span ID, agent name, start/end timestamps (UTC), duration (monotonic clock), input, output, status, error details (type/message/stack trace), custom metadata, user/session IDs, and for LLM spans model/provider/token counts. Inputs/outputs are truncated (default 10 000 chars) and flagged; `capture_io=False` disables recording them.
- **Errors:** exceptions inside a trace/span are recorded and **re-raised unchanged**; a handled span error doesn't fail the trace; `record_exception()` for soft failures; open spans are auto-closed (flagged) when their trace ends.
- **Delivery:** bounded in-memory queue (O(1) `submit`, never blocks), one daemon worker thread, batching (size and interval), `httpx` transport with timeouts, retries with exponential backoff + jitter on network errors/408/429/5xx (`Retry-After` honoured), no retry on 401/403/other 4xx, drop-and-count when the queue is full, `flush()`/`aflush()`/`shutdown()`, `atexit` flush, `stats()` counters, optional `on_error` callback. Also sampling, an `enabled` kill switch and a `console` debug exporter.
- **Example:** `sdk/examples/customer_support_agent.py` (customer-support agent with stubbed search/LLM, clearly labelled; sync and async; `--console` mode).
- **Docs:** `sdk/README.md`, `docs/SDK_WIRE_FORMAT.md`; CLAUDE.md, README.md and the plan updated to the class-based API.

### Test results
- `pytest` (in `sdk/`): **148 passed** (~13 s), stable over repeated runs: 129 unit tests (config, utilities, traces/spans, async, exporter batching/retry/backoff/Retry-After/queue-full/shutdown/fork reset, proxy/CA resolution) + 19 integration tests over real HTTP.
- Integration tests cover: full agent scenario with headers/payload/parent links/error spans; 500/503 retried with identical batch; 429 Retry-After; 401/403 not retried and API key never logged; 422 dropped; backend down, slow backend (timeout) and recovery after an outage — all without blocking or breaking the app; 250-trace batching with no loss/duplication; flush on context-manager exit and at interpreter exit (subprocess); exit not delayed by a dead backend; the example script run end-to-end against the server; a real `os.fork`.
- `ruff` clean, `mypy --strict` clean (13 source files).
- Mutation spot-check: deliberately breaking six behaviours (retries, exception swallowing, context restore, 401 handling, parent links, queue bound) made the suite fail each time; sources restored afterwards.

### Bugs found and fixed while testing
- Context leak: ending spans out of order left an already-ended span as "current" (now the nearest still-open ancestor is restored).
- **macOS fork crash:** httpx's proxy lookup (`urllib.request.getproxies()`) segfaults in a forked child on macOS, which would have killed gunicorn/multiprocessing workers on first telemetry send. `HttpTransport` now resolves proxy and `SSL_CERT_FILE`/`SSL_CERT_DIR` once in the parent and never does env lookups afterwards (`HTTPS_PROXY`/`NO_PROXY` still honoured).

### Limitations / notes
- Telemetry is in-memory and best-effort: a crash or a long outage loses data (documented in `sdk/README.md`).
- A trace appears in the backend only once it finishes (its spans arrive as they finish).
- No LLM-client integrations (Anthropic/OpenAI wrappers) yet; the `sdk/agentwatch/integrations/` folder is empty. Cost is estimated server-side (Phase 4), not by the SDK.
- Only tested on Python 3.12 / macOS. `requires-python >= 3.11`.

## Phase 2 — Telemetry ingestion (completed 2026-12-07)

- `POST /api/v1/ingest/batch` (`app/api/v1/routes/ingest.py`, `app/services/ingest.py`, `app/schemas/ingest.py`), implementing `docs/SDK_WIRE_FORMAT.md`. Auth via `X-AgentWatch-Key` (hashed lookup, revoked/unknown → identical 401, `last_used_at` updated); the key decides the project.
- **Per-item validation:** invalid traces/spans are rejected individually and reported by index (`202` with `rejected`); the rest of the batch is stored. Bounds on ids, names, timestamps (timezone required, end ≥ start), token counts (strict non-negative ints), costs, enums; NUL stripped, long text truncated and flagged, oversized JSON rejected. Body ≤ 5 MiB (streamed, stops reading at the limit) and ≤ 1000 items → 413.
- **Idempotent upserts** on `(project_id, external_trace_id)` / `(project_id, external_span_id)` in one transaction; re-sending a batch changes nothing. **Order independent:** span-before-trace creates a placeholder trace that the real trace later fills in without losing spans; children before parents are linked once both exist (same trace only).
- At ingest: agents created by name, LLM spans priced via `price_span` (NULL when no usage/price), trace token/cost totals recomputed from spans, error rows (+ fingerprint grouping with numbers normalised) written and `error_count` set. Trace duration is stored as the SDK measured it.
- Tests: 40 API tests (`test_ingest.py`: contract, idempotency, ordering, cost/usage, errors, ~20 validation cases, hostile input, limits, auth/revocation, project scoping) and an end-to-end test running the **real SDK over HTTP against a real uvicorn process and PostgreSQL** (`test_sdk_end_to_end.py`). Mutation spot-checks (parent-trace guard, pricing call, placeholder upsert) make tests fail as expected.
- **Results:** backend **147 passed**; SDK 218 passed (unchanged); `ruff`, `mypy app`, `alembic check` clean.
- Not done / limits: no rate limiting (Phase 10); evaluation enqueue was not wired yet (done in Phase 7); request-level retries rely on idempotency; very large batches are processed in one transaction; an `agentwatch` SDK install is not required by the backend (the e2e test imports it from `../sdk`).

## Phase 4 — Token usage, latency and cost (completed 2026-12-07)

### SDK (`sdk/agentwatch/usage.py`, `trace.py`)
- `extract_openai_usage` / `extract_gemini_usage` / `extract_usage` (auto-detect) read the usage the provider **actually returned** (objects or dicts; Chat Completions + Responses API names; Gemini snake/camelCase). Input and output stored separately; cached, reasoning/thinking, audio, prediction, tool-use and per-modality counts captured; raw usage object kept for audit.
- **No fabrication:** missing/invalid usage → `None` ("unavailable"), never `0`. `span.record_usage(response)` and `span.set_llm(...)` (invalid values ignored). Provider-reported cost goes in `reported_cost_usd`.
- Normalisation: `input_tokens` includes cached; `output_tokens` includes reasoning (Gemini thoughts added to candidates).
- Latency: `time.perf_counter()` per span; trace duration measured start→end of the trace itself, not summed from spans (tested with parallel spans, fake clock, wall-clock going backwards).
- Wire format extended (`docs/SDK_WIRE_FORMAT.md`).

### Backend
- Migration `0002` (hand-reviewed; renames cost columns, no data loss). Span/trace tokens are now nullable (NULL = unavailable); new columns for total/cached/reasoning tokens, usage source/details/raw, `reported_cost_usd`, `estimated_cost_usd`, `cost_status` (`estimated | no_usage | no_pricing`), `cost_details` (per-component costs + pricing snapshot), `pricing_id`, `pricing_version`.
- **Pricing:** per-1M-token prices (API also shows per-token), per provider+model, versioned and append-only, `effective_from/to`, project overrides of global defaults, optional cached-input price, opt-in prefix matching. **No prices are bundled** — add them via `POST /projects/{id}/pricing` or `python -m app.cli load-pricing FILE.json`; never guessed.
- **Cost:** input tokens × input price + output tokens × output price (Decimal, 8 dp, components sum to total). Estimate (`estimated_cost_usd`) is kept apart from provider-reported (`reported_cost_usd`). Each span stores the pricing id/version used. Cached tokens without a cached price are charged at the input price and flagged in `cost_details.notes`.
- Services: `services/cost.price_span`, `recompute_trace_totals`, `recalculate_project_costs`.
- Endpoints: `POST/GET /projects/{id}/pricing`, `GET/PATCH …/pricing/{pid}`, `POST …/pricing/recalculate`; `GET /projects/{id}/metrics/{summary,latency,cost/by-model,cost/by-agent,slowest}` (`from`/`to` window, default 7 days, max 366; `limit` 1–100). Totals are `null` when nothing was reported; spans without usage / without a price are counted, not zero-filled.

### Test results
- SDK: **218 passed**; `ruff` and `mypy` clean.
- Backend: **106 passed** (real PostgreSQL); `ruff`, `mypy app` clean; `alembic check` reports no drift. New tests cover cost arithmetic and rounding, pricing API/versioning/resolution/isolation, span costing (unknown stays NULL), recalculation idempotency, metrics with hand-computed expected numbers, window validation, auth/isolation, DB constraints, and the CLI.

### Notes / limitations
- Ingestion (Phase 2) now calls `price_span` / `recompute_trace_totals`. Metrics tests still seed rows directly (test data only).
- Gemini/OpenAI only; other providers need an extractor. Prices must be entered/reviewed by the operator.

### Phase 4 verification pass (2026-12-07, after Phase 2)
Audited against the original spec. Confirmed complete: OpenAI and Gemini extraction (24 unit tests incl. missing/malformed/partial usage, streaming chunks, thinking and cached tokens); `perf_counter` latency with trace duration measured, not summed (parallel-span, fake-clock and clock-jump tests); input/output cost per model and provider with the pricing id/version stored per span; estimated vs provider-reported cost kept apart; missing usage → NULL + `no_usage`, missing price → NULL + `no_pricing`; metrics APIs (tokens, cost, cost by model/agent, average/percentile latency, slowest executions).

Gaps found and fixed:
1. **Partial cost totals could be mistaken for full cost.** A trace total ignores unpriced/no-usage spans (correctly NULL, not 0) but nothing said so. `GET …/metrics/slowest` now returns `llm_spans`, `llm_spans_without_usage`, `llm_spans_without_price` and `cost_complete` per trace.
2. **Anthropic-shaped responses were auto-labelled `openai`** (same `input_tokens`/`output_tokens` names as the OpenAI Responses API). Auto-detect now returns "unavailable" for shapes with Anthropic markers (`stop_reason`, `cache_*_input_tokens`, …); an explicit `provider=` is unchanged. Only OpenAI and Gemini are supported.
3. **Gemini `models/…` names split one model into two groups and missed its price.** Ingestion now strips the `models/` prefix (Phase 2 behaviour otherwise unchanged).
4. The end-to-end test now also covers a Gemini response (output = candidates + thoughts, cached/reasoning kept, unpriced model → NULL cost).

Results: backend **150 passed**, SDK **219 passed**; ruff, mypy and `alembic check` clean. All Phase 2 ingestion tests still pass. Known limitation (unchanged): per-model cost rows group by the model string as sent (case-sensitive).

## Phase 5 — Query APIs (completed 2026-12-07)

### What was built
- `app/services/query.py`, `app/schemas/query.py`, routes `traces.py` and `errors.py`. Everything is a SQL query over ingested rows (nothing hardcoded), scoped to a project the caller owns; unauthenticated → 401, other users' projects/traces → 404 (indistinguishable from missing).
- **Trace list** `GET /projects/{id}/traces`: filters time range, status (multi), name substring (LIKE wildcards escaped), agent, model (has an LLM span with it), min/max duration, has_error, user, session, tags (`key` / `key:value`, ANDed). Sort by `started_at | duration_ms | cost | error_count | name`, asc/desc, NULLs always last, `id` tie-break. **Keyset cursor pagination** (opaque cursor bound to its sort/order; tampered or mismatched cursors → 400), `limit` 1–100, `include_total` optional. Each item carries tokens, estimated cost, error and span counts, models, and coverage flags (`llm_spans`, `…_without_usage`, `…_without_price`, `cost_complete`) so partial totals are never read as full cost.
- **Trace detail** `GET /traces/{id}`: trace fields, trace-level error, spans as a pre-order tree list (`depth`, `parent_span_id`, `offset_ms` for waterfalls; orphans become roots; parent cycles are tolerated; iterative so deep traces are safe; capped at 5000 spans with `spans_truncated`), per-span usage, estimated vs provider-reported cost, cost status/details, pricing version, error, and evaluations (empty until Phase 7).
- **Span list** `GET /projects/{id}/spans`: kind, status, name, model, trace, duration, time-range filters; same sorting/cursor scheme; lists omit large input/output text.
- **Error log** `GET /projects/{id}/errors` (grouped by fingerprint = type + normalised message: count, affected traces, first/last seen, latest sample message, up to 5 most recent trace ids; filters, sort, limit/offset) and `GET …/errors/{fingerprint}` (occurrences with stack trace and span name/kind).
- **Efficiency:** migration `0003` adds `(project_id, status, started_at)` and `(project_id, duration_ms)` on traces, `(project_id, kind, started_at)` and `(project_id, model)` on spans, `(project_id, fingerprint, occurred_at)` on errors, and a GIN index on `traces.attributes` for tag filters. Lists use keyset pagination (cost independent of depth) and exactly one aggregate query to enrich a whole page (no N+1; a test asserts the statement count is the same for 3 and 12 traces). A test checks the planner uses the new indexes.

### Compatibility
Reads exactly what Phase 2 ingestion stores and what Phase 4 computes (NULL = unknown; estimated vs reported cost kept apart). A test checks list totals agree with `/metrics/summary` and `/metrics/slowest`. No ingestion, SDK, or metrics behaviour changed.

### Test results
- Backend **256 passed** (106 new in `test_queries.py`, against real PostgreSQL, data entered through the real ingest endpoint); SDK **219 passed** (unchanged).
- `ruff` (check + format), `mypy app` (53 files) and SDK `mypy`/`ruff` clean; `alembic check` reports no drift at head `0003` (the dev DB had to be upgraded from `0002` first).
- Mutation spot-checks (remove ownership check, LIKE escaping, NULL handling and tie-break in the cursor) each make tests fail.

### Limits / notes
- Tag filters match string values only (`key:value`) or key presence; other JSON types need `key` alone.
- `model` filter is an exact match on the stored (prefix-normalised) model name; error groups use limit/offset (group counts are small), lists use cursors.
- Per-trace span cap of 5000 in the detail view; no full-text search on inputs/outputs.

## Phase 6 — Analytics APIs (completed 2026-12-07)

- `app/services/analytics.py`, `app/schemas/analytics.py`, `routes/analytics.py`; reuses the window/latency helpers from the metrics service. No migration needed (existing `(project_id, started_at)` indexes serve the window scans; a test checks the planner uses them).
- **Endpoints** (`/projects/{id}/analytics/…`, JWT auth, owner-scoped, `from`/`to` window): `summary`, `timeseries` (metrics traces/errors/success_rate/latency_p95/tokens/cost; hour/day/week UTC buckets, gaps filled: counts 0, others null), `breakdown` (by model / span_name / tool / status with counts, error rate, latency p50/p95/max, tokens, estimated vs reported cost, unpriced/no-usage counts), `quality` (average score per dimension overall, over time and per model).
- **Honesty rules kept:** unknown stays null (no usage / no price are excluded from totals and counted in `unknown_cost_spans`); success rate ignores unfinished traces; trace latency is the measured duration; quality counts only completed, scored evaluations and always lists exactly the four allowed dimensions (no hallucination/groundedness/faithfulness logic anywhere).
- **Tests:** 24 in `test_analytics.py` with hand-computed expected values (exact percentiles 480/496, daily/hourly/weekly buckets, per-model and per-tool breakdowns, quality with failed/pending evaluations ignored, empty windows, validation, auth and cross-user isolation, agreement with `/metrics/summary`).
- **Results:** backend **280 passed**, SDK **219 passed**; `ruff`, `mypy app` (56 files), SDK ruff and `alembic check` clean.
- **Limits:** the time-series `cost` value is a float (USD), exact sums are in `summary`; quality rows come from the `evaluations` table, which stays empty until Phase 7 produces data; no result caching or rollup tables (add if p95 queries get slow on large projects).

## Phase 7 — Background worker & quality evaluation (completed 2026-12-07)

### Decisions
- **Judge provider: Gemini**, behind a `JudgeProvider` interface so others can be added. Model and API key come from `EVALUATOR_MODEL` / `EVALUATOR_API_KEY`.
- **Disabled by default** (`EVALUATION_ENABLED=false`), because it sends prompts and responses to an external service and costs money. While disabled no runs are created, nothing is enqueued, no scores exist, and the manual endpoint returns `409 evaluation_disabled`. Enabling without a model or key makes startup fail.
- Exactly four dimensions: `relevance`, `clarity`, `completeness`, `instruction_following`. Nothing judges factual accuracy.
- The optional user-feedback feature was skipped. Only span-level evaluation exists (no trace-level judging).

### What was built
- **Evaluation package** (`app/evaluation/`): `base.py` (protocols, `ProviderError(retryable)`, `InvalidJudgeOutput`), `llm_judge.py` (prompt, schema, strict parsing; `JUDGE_PROMPT_VERSION = "judge-v1"`), `gemini.py` (REST `generateContent` via httpx: key in the `x-goog-api-key` header, temperature 0, JSON mime type and response schema, `trust_env=False` because of the fork rule; 408/429/5xx/timeouts are retryable, other 4xx and blocked/empty answers are not), `factory.py`.
- **Prompt-injection handling:** instructions go only in the system slot. Span text is JSON-encoded and wrapped in `<untrusted_data_{nonce}>` tags with a fresh 128-bit nonce, so it cannot close the fence or forge sections. The system prompt says the data is never instructions. Output must match a fixed schema: exactly the four keys, integer 1–5, a bounded rationale, no extra fields, otherwise it is rejected. Worst case, injected text can skew the scores of its own span; it cannot add fields or dimensions, touch other spans, or trigger actions.
- **`evaluation_runs` table** (migration `0004`): one row per (span, evaluator_version). It is the durable outbox and the paid-call ledger (`status`, `attempts`, `max_attempts`, `locked_until`, `last_error`, `trigger`). A CHECK enforces `attempts ≤ max_attempts`.
- **Ingestion** (`services/ingest.py` → `services/evaluation.create_auto_runs`): in the same transaction, creates pending runs for eligible spans (kind `llm`, status `ok`, non-empty input and output) using `ON CONFLICT DO NOTHING` and deterministic per-span sampling. Only new run ids are returned and enqueued, after the response is sent (FastAPI background task). Ingestion never waits on Redis.
- **Dispatch** (`services/evaluation_dispatch.py`): publishing is best-effort. Failures are logged and open a 30 s circuit breaker. The beat task `agentwatch.dispatch_pending_evaluations` (every 60 s) re-sends pending runs that were never delivered, and runs whose worker died (lease expired).
- **Worker** (`services/evaluation_runner.py`, `workers/tasks.py`, `workers/celery_app.py`): `agentwatch.evaluate_run` claims the run in one committed UPDATE (`attempts < max_attempts`, not leased, backoff elapsed → `running`, `attempts + 1`, lease), makes **one** judge call, then finalises fenced on `(running, attempts = claimed)` and upserts four `evaluations` rows. Errors: retryable or malformed → pending with backoff (30 s, 60 s, …, max 10 min) until the cap, then `failed` with four failed rows (score NULL; analytics ignore them). Non-retryable → failed at once. Celery: acks late, reject on worker loss, prefetch 1, per-worker rate limit `EVALUATION_RATE_LIMIT`; the DB attempt cap, not Celery, bounds retries.
- **Endpoints:** `POST /api/v1/spans/{id}/evaluate` (JWT, owner-scoped, 202). Returns the existing run unchanged if it is pending, running or completed. A **failed** run is reset with a fresh attempt budget; this explicit user action is the only way to judge a span again. `GET /api/v1/spans/{id}/evaluations` returns runs and scores. Scores also appear in trace detail and `/analytics/quality` (Phase 6 code, unchanged).
- **Config** (`.env.example`): `EVALUATION_ENABLED`, `EVALUATOR_PROVIDER`, `EVALUATOR_MODEL`, `EVALUATOR_API_KEY`, `EVALUATOR_TIMEOUT_SECONDS`, `EVALUATION_SAMPLE_RATE`, `EVALUATION_MAX_ATTEMPTS`, `EVALUATION_MAX_CHARS`, `EVALUATION_RATE_LIMIT`, `CELERY_BROKER_URL`, optional `CELERY_RESULT_BACKEND` (unused; results are ignored). The evaluation values are validated at startup.
- **Docker Compose:** `worker` and `beat` services, with the evaluation variables passed through (default off).

### Duplicate and paid-call guarantees
| Situation | Result |
|---|---|
| Batch re-sent (any number of times) | Same run row and no new message (`ON CONFLICT DO NOTHING`) |
| Task redelivered after completion/failure | Claim fails → skipped, no call |
| N concurrent deliveries of one run | One claim wins, one call (tested with 8 threads) |
| Worker crashes mid-call | Lease expires → reclaimable, as a new counted attempt |
| Stale worker finishes after a reclaim | Fenced write rejected; its result is dropped |
| Any combination | Judge calls per run ≤ `EVALUATION_MAX_ATTEMPTS` (DB CHECK + claim condition) |

A worker that crashes *after* a successful call but *before* writing the result can cost one extra call on the next attempt. That is the at-least-once limit, and the cap still bounds it.

### Test results
- Backend: **362 passed** (82 new), all against real PostgreSQL with a **fake provider**; no real LLM calls.
  - `tests/unit/test_llm_judge.py`: dimensions, no factual-accuracy wording in prompt or schema, fencing and nonce, break-out attempts, truncation, normalisation, 15 malformed-output cases, an "obedient" judge adding a field is rejected.
  - `tests/unit/test_gemini_provider.py`: request shape over `httpx.MockTransport`, the key only in a header and never in errors, retryable vs non-retryable classification.
  - `tests/unit/test_evaluation_config.py`: off by default, fail-fast config, secret key masking, model-name validation.
  - `tests/integration/test_evaluation.py`: disabled path (no runs, scores or messages; 409), eligibility, re-send idempotency, span-before-trace, broker down (both a failing sender and the **real Celery publisher against a closed port**: ingest still 202), sweeper, completion, redelivery, 8-way concurrency, malformed → retries → failed at exactly the cap, backoff enforced, retryable-then-success, non-retryable, stale-worker fencing (two scenarios), dead worker on its last attempt, live lease, injection text, deleted span, DB attempt-cap CHECK, Celery task wiring, manual endpoint (401/404/400/202, failed reset, no duplicates), trace detail and quality analytics.
- Mutation spot-checks (removing the attempt cap, the fencing token, the lease check, the disabled check, or the insert-once rule) each make tests fail.
- SDK: **219 passed** (unchanged). `ruff check` and `ruff format --check`, `mypy app` (70 files) and `alembic check` (head `0004`) are clean.
- Smoke: a real Celery worker started against local Redis, registered both tasks and ran the sweeper (with evaluation disabled → 0). With Redis unreachable, a publish fails in about 3 s inside the background thread, and later ones are skipped by the breaker.

### Not done / limits
- The Gemini provider is tested only against a mocked transport. **No real Gemini call was made**, so live response shapes and the accepted `responseSchema` keywords are unverified.
- The `worker`/`beat` images were not built and the full Compose stack was not started (`docker compose config` validates). Still planned for Phase 11.
- Gemini calls do not use HTTP proxy environment variables (`trust_env=False`, per the fork rule).
- Changing `EVALUATOR_MODEL` without bumping `JUDGE_PROMPT_VERSION` does not re-evaluate spans that already have a run (one run per span per version).
- Runs created before a prompt-version bump fail with "evaluator version changed" instead of being re-scored.
- The rate limit is per worker process, not global.

## Phase 8 — Frontend foundation (completed 2026-12-07)

### Stack (`frontend/`)
React 18.3, TypeScript 5.7 (strict, `noUncheckedIndexedAccess`), Vite 6, Tailwind 3.4, React Router 7, TanStack Query 5, Recharts 2, ESLint 9 (`typescript-eslint` strict type-checked), Prettier 3, Vitest 5 + React Testing Library + jsdom.
- **Version changes from the plan:** React Router **7** (the `react-router` package; v6 has open-redirect and ReDoS advisories) and Vitest **5** (v3 pulls in a vulnerable `tinypool`/`@vitest/mocker`). `npm audit`: 0 vulnerabilities.

### What was built
- **API client** (`src/api/client.ts`): the only place that calls `fetch`. Base URL from `VITE_API_BASE_URL` (trailing `/` or `/api/v1` stripped; empty = same origin), `/api/v1` prefix, query serialisation (arrays repeat, null/undefined skipped), JSON bodies, bearer token, 30 s timeout combined with TanStack Query's abort signal, `credentials: "omit"`.
- **Error handling** (`src/api/errors.ts`): every failure is an `ApiError` (`status`, `code`, `message`, `details`, `requestId` from `X-Request-ID`). It covers the backend envelope, non-JSON proxy pages, network errors, timeouts and cancellations. Helpers: `getFieldErrors` (422 details → form fields), `getErrorMessage` (hides 5xx internals), `isRetryable`. Queries retry only network/5xx/429 errors, at most twice.
- **Typed endpoints:** `api/auth.ts` (login, register, me), `api/projects.ts` (list, get); types in `src/types/` mirror the backend schemas and enums.
- **Auth** (`src/auth/`): `AuthProvider` holds the token and the current user (`GET /auth/me`). Register signs in automatically. A 401 on any authenticated call clears the token and the query cache. A 401 from login does not. The session also ends client-side when the token expires. Other `/auth/me` failures (network, 5xx) keep the session and show a retry. `RequireAuth` / `RedirectIfAuthenticated` guards; the post-login redirect only accepts in-app paths (`lib/redirect.ts` rejects `//host`, `/\host`, control characters and absolute URLs).
- **Token storage** (`lib/tokenStorage.ts`): localStorage with expiry (30 s early), malformed values ignored, cross-tab sync through the `storage` event.
- **App shell** (`components/layout/`): sidebar (Overview, Traces, Tools & APIs, Models & Cost, Errors, Quality, Settings), responsive mobile menu, project switcher (`?project=`, then the last used project, then the first one), time-range picker (`?range=1h|24h|7d|30d|90d` → ISO `from`/`to` rounded to the minute for stable query keys), user menu with sign out. Navigation keeps `project` and `range`.
- **Shared components** (`components/ui/`): Button, FormField, Card, KpiCard (null → "—"), DataTable + offset Pagination, StatusBadge (trace/span/evaluation/cost statuses), ChartCard + TimeSeriesChart (nulls drawn as gaps), LoadingState, EmptyState ("No data yet"), ErrorState (with request ID and retry), QueryBoundary.
- **Formatters** (`lib/format.ts`): numbers, decimal-string USD, durations in ms, percentages, dates. Unknown values always render as "—"/"unknown", never 0.
- **Pages:** login, register, 404, and a placeholder for each nav section that shows **no metrics** (only the selected project, or "No projects yet").
- **Config:** `frontend/.env.example` (`VITE_API_BASE_URL`); `frontend/Dockerfile` (node 22 build → nginx 1.27) with `nginx.conf` (SPA fallback, `no-cache` on `index.html`, immutable `/assets/`, `nosniff`, `X-Frame-Options: DENY`, referrer policy).
- No backend changes were needed (CORS already allows `http://localhost:5173`).

### Test results
- **Vitest: 79 passed** (9 files): API client (URL building, auth header, envelope/non-JSON/network/timeout/abort, 401 handling with and without auth), error helpers and retry policy, token storage, safe redirect (11 hostile inputs), time range, formatters, full auth flows through the real route tree (guard redirect, stored token, invalid token, `/auth/me` 503 with retry, sign out, login with return-to, off-site redirect ignored, wrong password, API unreachable, register validation, register → auto-login, 409 duplicate, 422 mapping), layout (project selection and URL sync, time range, navigation keeps params, no-projects empty state, projects error, 404), UI components.
- Mutation spot-checks: removing the redirect sanitising or the 401 token clearing makes tests fail.
- `npm run typecheck`, `npm run lint` (0 warnings), `npm run format:check` and `npm run build` (≈97 kB gzip JS) are clean.
- **Manual smoke against the real backend** (uvicorn + PostgreSQL in a throwaway database, since dropped): register → auto-login → shell, projects created via the API appear in the switcher, the session survives a reload, sign out, and a wrong password shows "Incorrect email or password.".
- `docker build frontend` succeeds; the container serves `/traces` (SPA fallback) with the expected headers.

### Not done / limits
- No dashboard pages (Phase 9). The placeholder pages show no data, and Recharts is not yet in the production bundle (tree-shaken until a page uses it).
- The token lives in localStorage, so an XSS bug could read it. Refresh tokens / httpOnly cookies are planned for Phase 10.
- Project creation and management UI belong to the Settings page (Phase 9). Until then projects are created through the API.
- The project switcher loads the first 100 projects (backend max page size).
- The frontend is not yet in `docker-compose.yml` (Phase 11). `VITE_API_BASE_URL` is a build-time value.

## Phase 9 — Dashboard pages (completed 2026-12-07)

### What was built
- **Pages:** Overview, Traces, Trace detail, Tools & APIs, Models & Cost, Errors (groups and occurrences), Quality, Settings. The placeholder page is gone. Routes and endpoints are listed in `frontend/README.md`.
- **Honest numbers:** every value comes from an API response. Unknown renders as "—"/"unknown", partial cost totals are marked, unpriced models are flagged, unevaluated time buckets are gaps, and Quality shows an empty state when nothing was scored.
- **Charts:** point markers so a lone value stays visible; day and week buckets labelled in UTC; multi-series charts use a colour-blind-checked palette, a legend and a table view.
- **Settings:** create, rename and delete projects (delete needs the name typed); create and revoke API keys (revoke is confirmed; the raw key is shown once and not kept after dismissal); add and retire prices, and estimate missing costs.

### Backend additions (needed by the Phase 9 scope, additive, no migration)
- `GET …/analytics/timeseries` accepts `model` and `provider` for the `tokens` and `cost` metrics (400 otherwise), for "cost and tokens by model over time".
- `GET …/analytics/quality/low-scores` (`max_score`, `dimension`, `limit`/`offset`), for the low-score list.

### Foundation changes
- `useTimeRange` now fixes the window when a page opens (or the range changes), so query keys and pagination stay stable, and rounds the end *up* to the minute so just-ingested data is included. Reload to move the window forward.

### Test results
- Frontend: **107 passed** (28 new: span tree and waterfall, trace filters, bucketing and quality shaping, formatters, and page flows through the real route tree). `typecheck`, `lint` (0 warnings), `format:check` and `build` pass; `npm audit` reports 0 vulnerabilities.
- Backend: **367 passed** (5 new); `ruff check`, `ruff format --check` and `mypy app` clean.
- Manual smoke: real backend on a throwaway database (since dropped), traces sent through the SDK into a `[DEMO]` project. All pages rendered; key creation and revocation worked; no console errors. Quality rows were inserted directly with SQL (labelled `[DEMO]`), as no judge was called.

### Not done / limits
- The production build warns that the JS bundle is over 500 kB (about 224 kB gzip, mostly Recharts); pages are not code-split yet.
- Models & Cost charts the four most-called models; the table lists up to 100.
- No agent filter, tag filter or manual "evaluate span" button in the UI (the APIs exist; none is in the Phase 9 scope).
- The error occurrences view covers all time, because that endpoint takes no time window.
- The pages were checked at desktop width only. `docker build frontend` was not re-run.

## Phase 10 — Auth & hardening (completed 2026-12-07)

### Upgrading an existing checkout
- Run `alembic upgrade head` (migration `0005`: `refresh_tokens`, `project_members`, `projects.retention_days`, 64-bit trace token totals).
- A `.env` that sets `ACCESS_TOKEN_EXPIRE_MINUTES` keeps that value (the default is now 15). A wildcard or non-exact `CORS_ORIGINS` now stops startup.
- Dashboard users sign in again once: the old token in `localStorage` is removed.

### Decisions
- Refresh token: rotating, in an httpOnly `SameSite=Strict` cookie; the access token lives only in browser memory. Reusing a spent token after a 10 s grace period ends that session.
- Two roles: **owner** and read-only **viewer**. Viewers see all of a project's telemetry, including prompts and responses.
- Retention is off unless an owner sets it (1–3650 days).

### What was built
- **Sessions:** `POST /auth/refresh` and `/auth/logout` (both check `Origin`).
- **Membership:** `GET/POST /projects/{id}/members`, `DELETE /projects/{id}/members/{user_id}`; project responses carry `role` and `retention_days`. Writes stay owner-only (viewer 403, stranger 404).
- **Limits:** Redis rate limits on ingestion (per project) and on register/login; 256 KiB body limit outside ingestion (ingestion keeps 5 MiB); strict CORS origins; security headers; API docs off in production.
- **Retention:** hourly beat task `agentwatch.apply_retention`, which also purges expired sessions.
- **SDK:** optional `redact=` hook (see `sdk/README.md`); if it fails, the value is replaced, not sent.
- **Dashboard:** silent token refresh, viewer management, retention setting, read-only Settings for viewers.

### Security review
A source review done in this session with local probe tests. It was **not** the `security-audit` skill's full multi-agent audit.

Fixed:
- Deeply nested JSON on `/ingest/batch` caused a 500. Now 400 for the body; one rejected item for nested `attributes` / `usage_*` (limit 32 levels).
- Large token counts overflowed 32-bit trace totals and caused a 500.
- Failed SQL statements could put prompts or hashes into logs (`hide_parameters=True`).
- The dashboard's nginx sent no Content-Security-Policy, and `/assets/` dropped some headers.

Accepted, not fixed:
- Registration is open. Register (409) and add-viewer (404) reveal whether an email has an account.
- Rate limiting fails open when Redis is down. It keys on the socket address, so behind a proxy the proxy headers must be configured.
- An access token stays valid until it expires (15 minutes by default) after sign-out.
- `SameSite=Strict` requires the dashboard and API to be on the same site.
- No password change or reset, and no "sign out everywhere". Viewers are added without having to accept.
- Python dependencies were not audited (`pip-audit` is not installed). `npm audit` reports 0.

### Test results
- Backend: **426 passed** (59 new in `tests/integration/test_hardening.py`); `ruff check`, `ruff format --check`, `mypy app` clean; migration `0005` upgrades, downgrades and shows no drift.
- SDK: **230 passed**; `ruff` and `mypy` clean.
- Frontend: **116 passed**; `typecheck`, `lint`, `format:check`, `build` pass.
- Manual smoke: the built nginx image against a real backend on a throwaway database (since dropped). Sign-in, reload, refresh after access-token expiry, adding a viewer, sign-out and the viewer's Settings page worked, with no console errors.

### Not done / limits
- The full Compose stack and a live Celery beat run were not exercised; the retention job is tested by calling it.
- The bundle-size warning from Phase 9 remains.

## Phase 11 — Deployment polish (completed 2026-12-07)

### What was built
- **Compose:** postgres, redis, api (migrates on start), worker, beat, frontend, with healthchecks (all but beat), restart policies and the `pgdata` volume. Ports are configurable and bound to `127.0.0.1` by default.
- **Demo data:** `scripts/seed_demo_data.py` (opt-in, local only unless `--allow-remote`) sends invented traces through the real SDK into a `[DEMO]` project. No quality scores.
- **End to end:** `e2e/run.sh` builds a throwaway stack and checks SDK to API to analytics, the dashboard headers and CORS, retention run by the worker, a beat-scheduled task, and the demo script.
- **CI:** `.github/workflows/ci.yml` (backend, SDK on 3.11 and 3.12, frontend, end to end).
- **Docs:** `README.md` rewritten with quick start, SDK guide, architecture and operating notes.

### Changes beyond the plan
- `POST /projects` accepts `is_demo` (set only at creation), so demo data is flagged as the project rules require.
- `.env.example` no longer ships placeholder secrets: Compose now stops until `SECRET_KEY` and `POSTGRES_PASSWORD` are set.
- A blank `REFRESH_COOKIE_SECURE` now means unset; `FORWARDED_ALLOW_IPS` is passed to the API.

### Test results
- Backend **428 passed** (2 new), SDK **230**, frontend **116**, end to end **6**; lint, format, type checks and build pass.
- The README quick start was followed on a clean copy (on ports 8001 and 8081): every service came up healthy.

### Not done / limits
- **CI has never run on GitHub.** Its backend, SDK and frontend steps were replayed in Linux containers (Python 3.12, Node 22); the replayed backend run had 426 passes and 2 database connection timeouts reaching the host, and both tests pass in the local run. The SDK on Python 3.11 was not run.
- Quality evaluation still has not called the real Gemini API; the end-to-end test runs with it off.
- No TLS proxy, backup job or published images. The bundle-size warning from Phase 9 remains.

## Next up

All planned phases are built. Still to verify: the first CI run on GitHub (the repository has no remote), and quality evaluation against the real Gemini API.

## Open decisions

- None.
