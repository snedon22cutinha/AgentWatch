# AgentWatch — Project Status

Last updated: 2026-12-07

Legend: ✅ done · 🔄 in progress · ⏳ pending

| # | Phase | Status |
|---|-------|--------|
| 0 | Project setup: docs, folder structure, plan | ✅ |
| 1 | Backend foundation: FastAPI app, config, DB, Alembic, all models, auth (register/login/JWT), projects, agents, API keys, health, Docker | ✅ |
| 2 | Telemetry ingestion API (`/ingest/batch`, trace/span upsert, API-key auth on ingest) | ⏳ **next** |
| 3 | Python SDK core (tracing, context propagation, batching exporter) | ⏳ |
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

## Next up

**Phase 2 — Telemetry ingestion API.** Waiting for instruction to begin.

## Open decisions

- Evaluator LLM provider default (plan assumes Anthropic, configurable to OpenAI or disabled).
- Whether to run the full Compose stack end-to-end now or at Phase 11.
