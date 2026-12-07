# AgentWatch — Project Status

Last updated: 2026-12-07 (Phase 3 SDK added)

Legend: ✅ done · 🔄 in progress · ⏳ pending

| # | Phase | Status |
|---|-------|--------|
| 0 | Project setup: docs, folder structure, plan | ✅ |
| 1 | Backend foundation: FastAPI app, config, DB, Alembic, all models, auth (register/login/JWT), projects, agents, API keys, health, Docker | ✅ |
| 2 | Telemetry ingestion API (`/ingest/batch` per `docs/SDK_WIRE_FORMAT.md`, trace/span upsert, API-key auth on ingest) | ⏳ **next** |
| 3 | Python SDK core (tracing, context propagation, batching exporter) | ✅ |
| 4 | Token & cost tracking (pricing seed data, cost calculation) | ⏳ |
| 5 | Query APIs (trace list/detail, filters, error log) | ⏳ |
| 6 | Analytics APIs (aggregations over real data) | ⏳ |
| 7 | Background worker & quality evaluation (4 dimensions) | ⏳ |
| 8 | Frontend foundation (Vite, Tailwind, routing, API client) | ⏳ |
| 9 | Dashboard pages | ⏳ |
| 10 | Hardening (rate limiting, retention, refresh tokens, security review) | ⏳ |
| 11 | Full Docker Compose (worker, frontend), CI, end-to-end test, final docs | ⏳ |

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

## Next up

**Phase 2 — Telemetry ingestion API.** It must implement `docs/SDK_WIRE_FORMAT.md` so the finished SDK can be tested against the real backend. Waiting for instruction to begin.

## Open decisions

- Evaluator LLM provider default (plan assumes Anthropic, configurable to OpenAI or disabled).
- Whether to run the full Compose stack end-to-end now or at Phase 11.
