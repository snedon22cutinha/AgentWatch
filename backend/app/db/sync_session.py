"""Synchronous engine/session factory for Celery workers (psycopg 3 driver).

Created lazily per process, so each forked worker child gets its own connection pool.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def get_sync_session_factory() -> sessionmaker[Session]:
    global _engine, _factory
    if _factory is None:
        # hide_parameters: a failed statement must not put prompts or hashes into the logs
        _engine = create_engine(
            get_settings().sync_database_url, pool_pre_ping=True, hide_parameters=True
        )
        _factory = sessionmaker(_engine, expire_on_commit=False)
    return _factory


def reset_sync_engine() -> None:
    """Drop the pool (called in forked children so connections are never shared)."""
    global _engine, _factory
    if _engine is not None:
        _engine.dispose(close=False)
    _engine = None
    _factory = None
