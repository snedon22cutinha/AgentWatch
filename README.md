# AgentWatch

**Observability and monitoring for AI agents.**

Add the `agentwatch` Python SDK to your agent and every execution is recorded as a trace of spans
(LLM calls, tool calls, API calls) with latency, token usage, estimated cost, success or failure,
and errors. A web dashboard turns that data into analytics, and an optional background evaluator
scores LLM responses for quality.

- Traces and nested spans, with a waterfall view
- Latency percentiles, success rate, errors grouped by cause
- Token usage and cost from a versioned price table (an unpriced model shows "unknown", never a guess)
- Quality scores on four dimensions: **relevance, clarity, completeness, instruction following**
- Projects with API keys, read-only viewers and optional data retention

## Quick start

Needs Docker with Compose.

```bash
cp .env.example .env
```

Set the two required values in `.env`:

- `SECRET_KEY`: 32 or more random characters (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`)
- `POSTGRES_PASSWORD`: any strong password

```bash
docker compose up --build
```

| | URL |
|---|---|
| Dashboard | http://localhost:8080 |
| API | http://localhost:8000 |
| API reference (OpenAPI) | http://localhost:8000/docs (off when `ENVIRONMENT=production`) |

Open the dashboard, create an account, create a project, then create an API key under
**Settings**. The key is shown once.

**Port already in use?** Set `API_PORT` and `DASHBOARD_PORT` in `.env`, and update
`CORS_ORIGINS` to the dashboard's new address. Then run `docker compose up --build` again, because
the API address is built into the dashboard.

The database is kept in the `pgdata` volume. `docker compose down` keeps it;
`docker compose down --volumes` deletes it.

### Try it with demo data

Needs Python 3.11+. This runs a pretend agent through the real SDK into a project named `[DEMO] Support agent`. The
models, token counts and prices are invented; no quality scores are created. It asks for an email
and password and creates that account if needed.

```bash
python3 -m venv sdk/.venv && sdk/.venv/bin/pip install -e "sdk[dev]"
```

```bash
sdk/.venv/bin/python scripts/seed_demo_data.py --create-demo-data
```

Add `--api-url http://localhost:<API_PORT>` if you changed the port.

## Instrument your agent

```bash
pip install -e ./sdk
```

```python
from agentwatch import AgentWatch

watch = AgentWatch(api_key="aw_...", endpoint="http://localhost:8000")

with watch.trace("customer-support-agent") as trace:
    trace.set_input("refund policy")
    with trace.span("knowledge-search", kind="tool") as span:
        span.set_output(search_documents("refund policy"))
    with trace.span("llm-response", kind="llm") as span:
        span.record_usage(llm_response, provider="openai")  # real provider usage; never guessed
    trace.set_output(answer)
```

It works with `async with`, nests automatically, records exceptions (and re-raises them), and
never blocks or breaks your app if the backend is down. See the [SDK guide](sdk/README.md)
(including redaction of sensitive data), the runnable
[example](sdk/examples/customer_support_agent.py) and the [wire format](docs/SDK_WIRE_FORMAT.md).

## Architecture

```
 ┌──────────────────────┐   HTTPS + API key    ┌──────────────────────────┐
 │ Your AI app          │  batched JSON spans  │ FastAPI backend (api)    │
 │  + agentwatch SDK    ├─────────────────────►│  /api/v1/ingest          │
 └──────────────────────┘                      │  /api/v1/projects, ...   │
 ┌──────────────────────┐   REST (JSON)        │                          │
 │ React dashboard      ├─────────────────────►│                          │
 │ (frontend, nginx)    │                      └───────┬──────────┬───────┘
 └──────────────────────┘                              │          │ enqueue
                                                       ▼          ▼
                                             ┌──────────────┐  ┌────────┐   ┌──────┐
                                             │ PostgreSQL   │  │ Redis  │◄──┤ beat │
                                             └──────▲───────┘  └───┬────┘   └──────┘
                                                    │              ▼
                                                    │      ┌────────────────┐
                                                    └──────┤ Celery worker  │
                                                           │ evaluation,    │
                                                           │ retention      │
                                                           └────────────────┘
```

| Path | Contents |
|------|----------|
| `backend/` | FastAPI service, models, Alembic migrations, Celery tasks |
| `sdk/` | `agentwatch` Python package |
| `frontend/` | React dashboard ([notes](frontend/README.md)) |
| `scripts/` | Demo data (opt-in) |
| `e2e/` | End-to-end test against the Compose stack |
| `docs/` | Implementation plan and wire format |

## Configuration

Everything is set with environment variables, documented in [.env.example](.env.example).

### Quality evaluation

Off by default. When enabled, **LLM inputs and outputs are sent to Google (Gemini)** and each
call costs money. Set `EVALUATION_ENABLED=true`, `EVALUATOR_MODEL` and `EVALUATOR_API_KEY`, then
restart. The Gemini integration has only been tested against a mock, so check the first scores
and the `worker` logs.

### Prices

No prices are bundled. Add them per project under **Settings**, or load defaults for every
project from a JSON file (format in `backend/app/cli.py`):

```bash
docker compose cp prices.json api:/tmp/prices.json
```

```bash
docker compose exec api python -m app.cli load-pricing /tmp/prices.json
```

## Running it for other people

The Compose file listens on `127.0.0.1` only. Before exposing it:

- Put a TLS reverse proxy in front, and set `ENVIRONMENT=production`.
- Serve the dashboard and API from the same site (for example `app.example.com` and
  `api.example.com`). Set `CORS_ORIGINS` to the dashboard's origin and `VITE_API_BASE_URL` to the
  API's URL, then rebuild.
- Set `FORWARDED_ALLOW_IPS` to the proxy's address so sign-in limits apply per client.
- Know that **registration is open** to anyone who can reach the API, and there is no password
  reset.
- Back up PostgreSQL.

Other limits are listed in [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Development

The backend tests use real PostgreSQL and Redis:

```bash
docker run -d --name agentwatch-pg -p 5433:5432 -e POSTGRES_USER=agentwatch -e POSTGRES_PASSWORD=agentwatch_dev -e POSTGRES_DB=agentwatch_test postgres:16-alpine
```

```bash
docker run -d --name agentwatch-redis -p 6380:6379 redis:7-alpine
```

| Part | Setup | Checks |
|------|-------|--------|
| `backend/` | `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` | `ruff check .`, `ruff format --check .`, `mypy app`, `pytest` |
| `sdk/` | same | `ruff check .`, `ruff format --check .`, `mypy agentwatch`, `pytest` |
| `frontend/` | `npm ci` | `npm run typecheck`, `lint`, `format:check`, `test`, `build` |

End to end (builds a throwaway stack on ports 18000 and 18080, then removes it):

```bash
e2e/run.sh
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs all of the above. Coding standards
and project rules are in [CLAUDE.md](CLAUDE.md).
