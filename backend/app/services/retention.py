"""Data retention: delete telemetry older than each project's ``retention_days``.

The cutoff is computed inside every DELETE from the project's *current* setting, so turning
retention off (or lengthening it) takes effect immediately, even mid-run. Deleting a trace
removes its spans, events, errors and evaluations by ``ON DELETE CASCADE``.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import ErrorRecord, Project, RefreshToken, TelemetryEvent, Trace

logger = logging.getLogger(__name__)

BATCH_SIZE = 1000


def _cutoff(project_id: uuid.UUID) -> Any:
    # NULL retention_days makes the comparison NULL, so nothing matches.
    return (
        select(func.now() - func.make_interval(0, 0, 0, Project.retention_days))
        .where(Project.id == project_id)
        .scalar_subquery()
    )


def _delete_in_batches(
    factory: sessionmaker[Session], model: Any, conditions: list[Any], batch_size: int
) -> int:
    """Short transactions, so ingestion is never blocked for long."""
    total = 0
    while True:
        with factory.begin() as session:
            ids = select(model.id).where(*conditions).limit(batch_size)
            deleted = len(
                session.execute(delete(model).where(model.id.in_(ids)).returning(model.id)).all()
            )
        total += deleted
        if deleted < batch_size:
            return total


def apply_retention(factory: sessionmaker[Session], batch_size: int = BATCH_SIZE) -> int:
    """Return the number of traces deleted."""
    with factory() as session:
        project_ids = list(
            session.scalars(select(Project.id).where(Project.retention_days.is_not(None)))
        )
    traces = 0
    for pid in project_ids:
        deleted = _delete_in_batches(
            factory,
            Trace,
            [Trace.project_id == pid, Trace.started_at < _cutoff(pid)],
            batch_size,
        )
        # Rows not attached to any trace expire by their own timestamp.
        for model, when in (
            (ErrorRecord, ErrorRecord.occurred_at),
            (TelemetryEvent, TelemetryEvent.timestamp),
        ):
            _delete_in_batches(
                factory,
                model,
                [model.project_id == pid, model.trace_id.is_(None), when < _cutoff(pid)],
                batch_size,
            )
        if deleted:
            logger.info("retention removed %d trace(s) from project %s", deleted, pid)
        traces += deleted
    return traces


def purge_expired_sessions(factory: sessionmaker[Session], batch_size: int = BATCH_SIZE) -> int:
    return _delete_in_batches(
        factory, RefreshToken, [RefreshToken.expires_at < func.now()], batch_size
    )
