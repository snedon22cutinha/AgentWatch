"""Celery application.

Run a worker:   celery -A app.workers.celery_app worker -Q evaluations -l info
Run the beat:   celery -A app.workers.celery_app beat -l info   (exactly one instance)
"""

from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init

from app.core.config import get_settings
from app.core.logging import configure_logging

EVALUATION_QUEUE = "evaluations"
SWEEP_INTERVAL_SECONDS = 60.0
RETENTION_INTERVAL_SECONDS = 3600.0


def create_celery() -> Celery:
    settings = get_settings()
    app = Celery(
        "agentwatch",
        broker=settings.broker_url or "memory://",
        backend=settings.celery_result_backend or None,
        include=["app.workers.tasks"],
    )
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        task_ignore_result=True,
        timezone="UTC",
        enable_utc=True,
        # Redelivery is safe (runs are claimed in the DB), so ack late and never lose a run.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_default_queue=EVALUATION_QUEUE,
        task_routes={"agentwatch.*": {"queue": EVALUATION_QUEUE}},
        # Publishing from the API must fail fast when Redis is down (ingestion never waits).
        broker_connection_timeout=2,
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "socket_connect_timeout": 2,
            "socket_timeout": 2,
            "visibility_timeout": 3600,
        },
        beat_schedule={
            "dispatch-pending-evaluations": {
                "task": "agentwatch.dispatch_pending_evaluations",
                "schedule": SWEEP_INTERVAL_SECONDS,
            },
            "apply-retention": {
                "task": "agentwatch.apply_retention",
                "schedule": RETENTION_INTERVAL_SECONDS,
            },
        },
    )
    return app


celery_app = create_celery()


@worker_process_init.connect
def _reset_after_fork(**_: object) -> None:
    """Each forked worker child builds its own DB pool and HTTP client."""
    from app.db.sync_session import reset_sync_engine
    from app.workers import tasks

    reset_sync_engine()
    tasks.reset_evaluator()
    configure_logging(get_settings().log_level)
