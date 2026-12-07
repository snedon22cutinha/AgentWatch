"""Best-effort enqueueing of evaluation runs from the API process.

Ingestion never depends on this: runs are already committed as ``pending`` rows, and the beat
sweeper (``agentwatch.dispatch_pending_evaluations``) re-sends any that were not delivered. So a
Redis/worker outage only delays evaluation. A short circuit breaker stops the API from trying to
reach a broker that just failed on every request.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections.abc import Callable, Sequence

logger = logging.getLogger(__name__)

BREAKER_SECONDS = 30.0
_lock = threading.Lock()
_open_until = 0.0


def _send_with_celery(run_id: uuid.UUID) -> None:
    from app.workers.tasks import evaluate_run

    evaluate_run.apply_async(args=[str(run_id)], retry=False)


# Replaceable in tests (no broker needed).
sender: Callable[[uuid.UUID], None] = _send_with_celery


def enqueue_runs(run_ids: Sequence[uuid.UUID]) -> int:
    """Send one message per run. Returns how many were sent. Never raises."""
    global _open_until
    if not run_ids:
        return 0
    with _lock:
        if time.monotonic() < _open_until:
            logger.info("broker circuit open; %d run(s) left for the sweeper", len(run_ids))
            return 0
    sent = 0
    for rid in run_ids:
        try:
            sender(rid)
            sent += 1
        except Exception as exc:  # broker down / misconfigured: the sweeper will deliver later
            with _lock:
                _open_until = time.monotonic() + BREAKER_SECONDS
            logger.warning(
                "could not enqueue evaluation runs (%s); %d left pending for the sweeper",
                type(exc).__name__,
                len(run_ids) - sent,
            )
            break
    return sent


async def enqueue_runs_async(run_ids: Sequence[uuid.UUID]) -> int:
    if not run_ids:
        return 0
    return await asyncio.to_thread(enqueue_runs, list(run_ids))


def reset_breaker() -> None:
    global _open_until
    with _lock:
        _open_until = 0.0
