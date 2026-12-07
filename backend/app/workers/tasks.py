"""Celery tasks. Thin wrappers: all logic lives in ``services.evaluation_runner``."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.core.config import get_settings
from app.db.sync_session import get_sync_session_factory
from app.evaluation.base import Evaluator
from app.evaluation.factory import build_evaluator
from app.services import evaluation_runner, retention
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_evaluator: Evaluator | None = None
_evaluator_built = False


def get_evaluator() -> Evaluator | None:
    global _evaluator, _evaluator_built
    if not _evaluator_built:
        _evaluator = build_evaluator(get_settings())
        _evaluator_built = True
    return _evaluator


def set_evaluator(evaluator: Evaluator | None) -> None:
    """Install an evaluator explicitly (tests use a fake provider through this)."""
    global _evaluator, _evaluator_built
    _evaluator, _evaluator_built = evaluator, True


def reset_evaluator() -> None:
    global _evaluator, _evaluator_built
    _evaluator, _evaluator_built = None, False


def _lease_seconds() -> float:
    return get_settings().evaluator_timeout_seconds * 2 + 60


@celery_app.task(
    name="agentwatch.evaluate_run",
    bind=True,
    max_retries=None,  # bounded by the run's attempt cap in the DB, not by Celery
    rate_limit=get_settings().evaluation_rate_limit or None,
    acks_late=True,
)
def evaluate_run(self: Any, run_id: str) -> str:
    outcome = evaluation_runner.execute_run(
        get_sync_session_factory(),
        get_evaluator(),
        uuid.UUID(run_id),
        lease_seconds=_lease_seconds(),
    )
    if outcome.status == "retry" and outcome.retry_in is not None:
        # A retry re-enters execute_run, which must claim (and count) a new attempt first.
        raise self.retry(countdown=outcome.retry_in)
    return outcome.status


@celery_app.task(name="agentwatch.dispatch_pending_evaluations", acks_late=True)
def dispatch_pending_evaluations() -> int:
    """Periodic sweeper: re-send pending runs that were never delivered or whose worker died."""
    if not get_settings().evaluation_enabled:
        return 0
    ids = evaluation_runner.find_dispatchable_runs(get_sync_session_factory())
    for rid in ids:
        evaluate_run.apply_async(args=[str(rid)])
    if ids:
        logger.info("re-dispatched %d evaluation run(s)", len(ids))
    return len(ids)


@celery_app.task(name="agentwatch.apply_retention", acks_late=True)
def apply_retention() -> int:
    """Periodic: delete telemetry past each project's retention period, and expired sessions."""
    factory = get_sync_session_factory()
    retention.purge_expired_sessions(factory)
    return retention.apply_retention(factory)
