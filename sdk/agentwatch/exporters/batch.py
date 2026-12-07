"""Non-blocking, bounded, retrying batch exporter.

Finished traces/spans are put on an in-memory queue by ``submit`` (O(1), never blocks, never
raises). A single daemon worker thread groups them into batches and hands each batch to a
:class:`~agentwatch.exporters.base.Transport`, retrying transient failures with exponential
backoff and jitter. If the queue is full, new items are dropped and counted -- the monitored
application is never slowed down or broken by telemetry.
"""

from __future__ import annotations

import logging
import os
import random
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable
from typing import Any

from agentwatch._version import __version__
from agentwatch.config import AgentWatchConfig
from agentwatch.errors import DeliveryError
from agentwatch.exporters.base import Transport

logger = logging.getLogger("agentwatch")

_LOG_INTERVAL = 30.0  # seconds between repeated delivery-failure warnings


class BatchExporter:
    def __init__(
        self,
        transport: Transport,
        config: AgentWatchConfig,
        *,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self._transport = transport
        self._config = config
        self._on_error = on_error
        self._cv = threading.Condition()
        self._queue: deque[tuple[str, dict[str, Any], float]] = deque()
        self._inflight = 0
        self._flush_requests = 0
        self._stopping = False
        self._closed = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._stats: dict[str, int] = {
            "queued": 0,
            "sent_batches": 0,
            "sent_traces": 0,
            "sent_spans": 0,
            "retries": 0,
            "failed_batches": 0,
            "lost_items": 0,
            "dropped_items": 0,
        }
        self._last_warning = 0.0
        self._warned_full = False
        if hasattr(os, "register_at_fork"):
            ref = weakref.ref(self)

            def _reset_in_child() -> None:
                exporter = ref()
                if exporter is not None:
                    exporter._after_fork()

            os.register_at_fork(after_in_child=_reset_in_child)

    # -- producer side -------------------------------------------------------------------

    def submit(self, kind: str, record: dict[str, Any]) -> bool:
        """Queue a finished ``"trace"`` or ``"span"`` record. Returns False if it was dropped."""
        try:
            with self._cv:
                if self._closed:
                    return False
                if len(self._queue) >= self._config.max_queue_size:
                    self._stats["dropped_items"] += 1
                    dropped = self._stats["dropped_items"]
                    if not self._warned_full or dropped % 1000 == 0:
                        self._warned_full = True
                        logger.warning(
                            "agentwatch: telemetry queue is full (%d items); dropping new "
                            "items (%d dropped so far). Is the backend reachable?",
                            self._config.max_queue_size,
                            dropped,
                        )
                    return False
                self._queue.append((kind, record, time.monotonic()))
                self._stats["queued"] += 1
                self._ensure_worker()
                self._cv.notify_all()
            return True
        except Exception:
            logger.debug("agentwatch: submit failed", exc_info=True)
            return False

    def stats(self) -> dict[str, int]:
        with self._cv:
            snapshot = dict(self._stats)
            snapshot["pending"] = len(self._queue) + self._inflight
            return snapshot

    # -- lifecycle -----------------------------------------------------------------------

    def flush(self, timeout: float | None = 10.0) -> bool:
        """Wait until everything queued so far has been delivered or given up on.

        Returns True if the queue drained within ``timeout`` (delivery failures are visible in
        :meth:`stats`), False on timeout.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cv:
            self._flush_requests += 1
            self._cv.notify_all()
            try:
                while self._queue or self._inflight:
                    if self._queue:
                        self._ensure_worker()
                    remaining = None if deadline is None else deadline - time.monotonic()
                    if remaining is not None and remaining <= 0:
                        return False
                    self._cv.wait(1.0 if remaining is None else min(remaining, 1.0))
                return True
            finally:
                self._flush_requests -= 1

    def shutdown(self, timeout: float = 5.0) -> bool:
        """Flush (up to ``timeout`` seconds), stop the worker and close the transport."""
        start = time.monotonic()
        drained = self.flush(timeout)
        with self._cv:
            self._closed = True
            self._stopping = True
            self._cv.notify_all()
        self._stop_event.set()  # aborts any pending retry sleep
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(max(min(timeout - (time.monotonic() - start), 1.0), 0.1))
        try:
            self._transport.close()
        except Exception:
            logger.debug("agentwatch: closing transport failed", exc_info=True)
        return drained

    def _after_fork(self) -> None:
        # Runs in a forked child: locks/threads from the parent are unusable. Drop the parent's
        # queued items (the parent still delivers them) and start fresh lazily.
        self._cv = threading.Condition()
        self._queue = deque()
        self._inflight = 0
        self._flush_requests = 0
        self._thread = None
        self._stop_event = threading.Event()
        reset = getattr(self._transport, "reset_after_fork", None)
        if callable(reset):
            reset()

    # -- worker --------------------------------------------------------------------------

    def _ensure_worker(self) -> None:
        # caller holds self._cv
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._run, name="agentwatch-exporter", daemon=True
            )
            self._thread.start()

    def _run(self) -> None:
        while True:
            try:
                items = self._next_batch()
                if items is None:
                    return
                try:
                    self._deliver(items)
                except Exception:  # defensive: the worker must never die
                    logger.debug("agentwatch: unexpected delivery error", exc_info=True)
                finally:
                    with self._cv:
                        self._inflight -= len(items)
                        self._cv.notify_all()
            except Exception:
                logger.debug("agentwatch: worker loop error", exc_info=True)
                time.sleep(0.1)

    def _next_batch(self) -> list[tuple[str, dict[str, Any], float]] | None:
        cfg = self._config
        with self._cv:
            while True:
                if self._queue:
                    due = self._queue[0][2] + cfg.flush_interval - time.monotonic()
                    if (
                        len(self._queue) >= cfg.max_batch_size
                        or self._flush_requests
                        or self._stopping
                        or due <= 0
                    ):
                        break
                    self._cv.wait(due)
                elif self._stopping:
                    return None
                else:
                    self._cv.wait(1.0)
            n = min(len(self._queue), cfg.max_batch_size)
            items = [self._queue.popleft() for _ in range(n)]
            self._inflight += n
            return items

    def _build_payload(self, items: list[tuple[str, dict[str, Any], float]]) -> dict[str, Any]:
        return {
            "sdk": {"name": "agentwatch-python", "version": __version__},
            "project": self._config.project,
            "environment": self._config.environment,
            "traces": [rec for kind, rec, _ in items if kind == "trace"],
            "spans": [rec for kind, rec, _ in items if kind == "span"],
        }

    def _deliver(self, items: list[tuple[str, dict[str, Any], float]]) -> None:
        cfg = self._config
        payload = self._build_payload(items)
        attempt = 0
        while True:
            try:
                self._transport.send(payload)
            except DeliveryError as exc:
                error = exc
            except Exception as exc:  # a custom transport misbehaved: treat as transient
                error = DeliveryError(f"unexpected error: {type(exc).__name__}", retryable=True)
            else:
                with self._cv:
                    self._stats["sent_batches"] += 1
                    self._stats["sent_traces"] += len(payload["traces"])
                    self._stats["sent_spans"] += len(payload["spans"])
                return

            if not error.retryable or attempt >= cfg.max_retries or self._stop_event.is_set():
                self._give_up(payload, error, attempt)
                return
            if error.retry_after is not None:
                delay = error.retry_after
            else:
                delay = cfg.retry_backoff * (2**attempt) * random.uniform(0.5, 1.0)
            delay = min(delay, cfg.max_retry_delay)
            with self._cv:
                self._stats["retries"] += 1
            if self._stop_event.wait(delay):
                self._give_up(payload, error, attempt)
                return
            attempt += 1

    def _give_up(self, payload: dict[str, Any], error: DeliveryError, attempts: int) -> None:
        lost = len(payload["traces"]) + len(payload["spans"])
        with self._cv:
            self._stats["failed_batches"] += 1
            self._stats["lost_items"] += lost
        now = time.monotonic()
        if now - self._last_warning >= _LOG_INTERVAL:
            self._last_warning = now
            logger.warning(
                "agentwatch: could not deliver %d telemetry item(s) after %d attempt(s): %s",
                lost,
                attempts + 1,
                error,
            )
        if self._on_error is not None:
            try:
                self._on_error(error)
            except Exception:
                logger.debug("agentwatch: on_error callback raised", exc_info=True)
