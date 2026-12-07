"""Test harness: real PostgreSQL, schema built by running the Alembic migrations.

Environment is configured BEFORE the app is imported. The test database is dropped and
recreated once per session; tables are truncated after every test.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import psycopg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

BACKEND_DIR = Path(__file__).resolve().parents[1]

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://agentwatch:agentwatch_dev@localhost:5433/agentwatch_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6380/15")

_url = make_url(TEST_DATABASE_URL)
if not (_url.database or "").endswith("_test"):
    raise RuntimeError("Refusing to run tests: the test database name must end with '_test'")

os.environ.update(
    ENVIRONMENT="test",
    SECRET_KEY="test-secret-key-for-unit-tests-only-0123456789",
    DATABASE_URL=TEST_DATABASE_URL,
    REDIS_URL=TEST_REDIS_URL,
    # Off by default so unrelated tests can sign up freely; the limit tests turn them on.
    AUTH_RATE_LIMIT_PER_MINUTE="0",
    INGEST_RATE_LIMIT_PER_MINUTE="0",
)

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402

TABLES = (
    "evaluation_runs, evaluations, errors, telemetry_events, spans, traces, api_keys, agents, projects, "
    "users, model_pricing, project_members, refresh_tokens"
)


def _admin_dsn() -> str:
    return f"postgresql://{_url.username}:{_url.password}@{_url.host}:{_url.port}/postgres"


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    """(Re)create the test database and migrate it to head with Alembic."""
    name = _url.database
    with psycopg.connect(_admin_dsn(), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}"')
    run_alembic("upgrade", "head")


def run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest_asyncio.fixture(scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables(engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))


@pytest_asyncio.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session


@pytest_asyncio.fixture
async def client(engine: AsyncEngine):  # type: ignore[no-untyped-def]
    import httpx

    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _override() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


PASSWORD = "correct-horse-battery"


@pytest.fixture
def make_user(client):  # type: ignore[no-untyped-def]
    """Register + log in a user; returns (auth_headers, user_json)."""

    async def _make(email: str = "alice@example.com") -> tuple[dict[str, str], dict]:
        r = await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
        assert r.status_code == 201, r.text
        user = r.json()
        r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}, user

    return _make


@pytest_asyncio.fixture
async def alice(make_user: Callable):  # type: ignore[type-arg]
    return await make_user("alice@example.com")


@pytest_asyncio.fixture
async def bob(make_user: Callable):  # type: ignore[type-arg]
    return await make_user("bob@example.com")


@pytest.fixture
def settings():  # type: ignore[no-untyped-def]
    return get_settings()
