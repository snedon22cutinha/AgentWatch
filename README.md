# AgentWatch

**Observability and monitoring for AI agents.**

AgentWatch lets developers see what their AI applications are actually doing. Add the
`agentwatch` Python SDK to your agent, and every execution is recorded as a trace of
spans — LLM calls, tool calls, external API calls — with latency, token usage,
estimated cost, success/failure and errors. A web dashboard turns that data into
analytics, and an optional background evaluator scores LLM responses for quality.

> **Status:** early development. See [PROJECT_STATUS.md](PROJECT_STATUS.md) for what
> is done and what is next, and [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)
> for the full plan.

## Features (planned)

1. **Agent execution tracking** — every run of your agent becomes a trace.
2. **Traces and spans** — nested spans show the full call tree of a run.
3. **API and tool-call monitoring** — tool and HTTP calls are captured as their own spans.
4. **Latency measurement** — per span and per trace, with p50/p95/p99 analytics.
5. **Token tracking** — input and output tokens per LLM call.
6. **Cost estimation** — calculated from a versioned per-model pricing table (unknown models show "unknown", never a guess).
7. **Success / failure monitoring** — status per span and trace, success rate over time.
8. **Error logging** — exception type, message and stack trace, grouped and searchable.
9. **Response quality evaluation** — LLM-as-judge scores on four dimensions:
   **relevance, clarity, completeness, instruction following.**
10. **Analytics dashboard** — trends and breakdowns by model, agent and time range.

## Planned technology stack

| Layer | Technology |
|-------|------------|
| Backend API | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async) |
| Database | PostgreSQL 16, Alembic migrations |
| Background jobs | Celery with Redis as broker |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, Recharts, TanStack Query |
| SDK | Python package `agentwatch` (httpx, contextvars-based tracing) |
| Infrastructure | Docker, Docker Compose |
| Testing | pytest, pytest-asyncio, Vitest, React Testing Library |
| Tooling | ruff, mypy, ESLint, Prettier |

## Repository layout

```
.
├── backend/           FastAPI service, ORM models, Alembic, Celery workers, tests
│   ├── app/
│   │   ├── api/v1/routes/   HTTP endpoints
│   │   ├── core/            settings, logging, security, errors
│   │   ├── db/              engine, sessions, base, seed helpers
│   │   ├── models/          SQLAlchemy models
│   │   ├── schemas/         Pydantic schemas
│   │   ├── services/        business logic
│   │   ├── evaluation/      quality evaluators (4 dimensions)
│   │   └── workers/         Celery app and tasks
│   ├── alembic/
│   └── tests/{unit,integration}
├── sdk/               `agentwatch` Python package, tests, examples
├── frontend/          React dashboard
├── docs/              Implementation plan and design docs
├── scripts/           Developer scripts (clearly-labelled demo data seeding, etc.)
├── CLAUDE.md          Architecture, coding standards, rules
└── PROJECT_STATUS.md  Phase tracker
```

## SDK usage (target API — not implemented yet)

```python
import agentwatch

agentwatch.init(api_key="aw_...", endpoint="http://localhost:8000", project="support-bot")

@agentwatch.trace(name="answer_question")
def answer(question: str) -> str:
    docs = search_docs(question)          # tool span
    return call_llm(question, docs)       # llm span

@agentwatch.span(kind="tool")
def search_docs(q: str) -> list[str]: ...

@agentwatch.span(kind="llm")
def call_llm(q: str, docs: list[str]) -> str:
    resp = client.messages.create(...)
    agentwatch.record_usage(model=resp.model,
                            input_tokens=resp.usage.input_tokens,
                            output_tokens=resp.usage.output_tokens)
    return resp.content[0].text
```

## Getting started

Setup instructions will be added as the backend and Docker Compose phases are
completed. Configuration is via environment variables — see [.env.example](.env.example).
