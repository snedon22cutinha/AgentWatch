"""BatchExporter behaviour with an in-memory transport: batching, retries, limits, shutdown."""

import threading
import time

import pytest

from agentwatch.config import build_config
from agentwatch.exporters import BatchExporter
from tests.helpers import delivery_error, wait_until

BASE = dict(
    api_key="k",
    endpoint="http://localhost:1",
    flush_interval=0.02,
    retry_backoff=0.01,
    max_retry_delay=0.05,
)


def make(transport, errors=None, **overrides):
    cfg = build_config(**{**BASE, **overrides})
    exporter = BatchExporter(transport, cfg, on_error=errors.append if errors is not None else None)
    return exporter


def span(i):
    return {"span_id": f"s{i}", "name": f"span-{i}"}


@pytest.fixture
def exporters():
    created = []

    def _make(transport, errors=None, **kw):
        e = make(transport, errors, **kw)
        created.append(e)
        return e

    yield _make
    for e in created:
        e.shutdown(timeout=1)


def test_payload_shape(exporters, transport):
    e = exporters(transport, project="p", environment="prod")
    e.submit("trace", {"trace_id": "t"})
    e.submit("span", span(1))
    assert e.flush(5)
    payload = transport.payloads[0]
    assert payload["sdk"]["name"] == "agentwatch-python" and payload["sdk"]["version"]
    assert (payload["project"], payload["environment"]) == ("p", "prod")
    assert payload["traces"] == [{"trace_id": "t"}] and payload["spans"] == [span(1)]


def test_items_are_batched_up_to_max_batch_size(exporters, transport):
    transport.gate = threading.Event()
    e = exporters(transport, max_batch_size=3, flush_interval=60)
    for i in range(7):
        e.submit("span", span(i))
    transport.gate.set()
    assert e.flush(5)
    sizes = [len(p["spans"]) for p in transport.payloads]
    assert sum(sizes) == 7 and max(sizes) <= 3 and len(sizes) >= 3
    assert [s["span_id"] for s in transport.spans()] == [f"s{i}" for i in range(7)]  # in order


def test_items_are_sent_after_flush_interval_without_explicit_flush(exporters, transport):
    e = exporters(transport, flush_interval=0.05)
    e.submit("span", span(1))
    assert wait_until(lambda: len(transport.spans()) == 1)


def test_items_wait_for_the_interval_so_they_can_be_batched(exporters, transport):
    e = exporters(transport, flush_interval=0.3, max_batch_size=100)
    for i in range(5):
        e.submit("span", span(i))
    time.sleep(0.05)
    assert transport.payloads == []  # still waiting to fill the batch
    assert wait_until(lambda: len(transport.payloads) == 1)
    assert len(transport.payloads[0]["spans"]) == 5


def test_full_batch_is_sent_immediately(exporters, transport):
    e = exporters(transport, flush_interval=60, max_batch_size=4)
    for i in range(4):
        e.submit("span", span(i))
    assert wait_until(lambda: len(transport.spans()) == 4, timeout=2)


def test_flush_times_out_when_transport_is_stuck(exporters, transport):
    transport.gate = threading.Event()
    e = exporters(transport)
    e.submit("span", span(1))
    start = time.monotonic()
    assert e.flush(0.2) is False
    assert time.monotonic() - start < 1.5
    transport.gate.set()
    assert e.flush(5) is True


def test_queue_full_drops_new_items_without_blocking_or_raising(exporters, transport, caplog):
    transport.gate = threading.Event()  # nothing can be delivered
    e = exporters(transport, max_queue_size=5, max_batch_size=1, flush_interval=60)
    start = time.monotonic()
    results = [e.submit("span", span(i)) for i in range(50)]
    assert time.monotonic() - start < 0.5  # never blocks
    accepted = sum(results)
    assert 5 <= accepted <= 6  # queue of 5 plus at most one in flight
    stats = e.stats()
    assert stats["dropped_items"] == 50 - accepted
    assert "queue is full" in caplog.text
    transport.gate.set()
    assert e.flush(5)
    assert len(transport.spans()) == accepted


def test_retries_transient_errors_then_succeeds(exporters, transport):
    transport.script.extend([delivery_error(), delivery_error()])
    e = exporters(transport)
    e.submit("span", span(1))
    assert e.flush(5)
    stats = e.stats()
    assert transport.attempts == 3 and len(transport.spans()) == 1
    assert stats["retries"] == 2 and stats["sent_spans"] == 1 and stats["failed_batches"] == 0


def test_same_payload_is_resent_on_retry(exporters, transport):
    transport.script.append(delivery_error())
    e = exporters(transport)
    e.submit("span", span(1))
    e.submit("span", span(2))
    assert e.flush(5)
    assert [s["span_id"] for s in transport.spans()] == ["s1", "s2"]  # no loss, no duplicates


def test_non_retryable_error_is_not_retried_and_reported(exporters, transport):
    errors = []
    transport.script.append(delivery_error(retryable=False, status_code=400))
    e = exporters(transport, errors)
    e.submit("span", span(1))
    assert e.flush(5)
    stats = e.stats()
    assert transport.attempts == 1 and transport.spans() == []
    assert stats["failed_batches"] == 1 and stats["lost_items"] == 1 and stats["retries"] == 0
    assert len(errors) == 1 and errors[0].status_code == 400


def test_gives_up_after_max_retries(exporters, transport):
    errors = []
    transport.script.extend([delivery_error()] * 10)
    e = exporters(transport, errors, max_retries=2)
    e.submit("span", span(1))
    e.submit("trace", {"trace_id": "t"})
    assert e.flush(5)
    stats = e.stats()
    assert transport.attempts == 3  # first try + 2 retries
    assert stats["failed_batches"] == 1 and stats["lost_items"] == 2 and len(errors) == 1


def test_zero_retries_means_one_attempt(exporters, transport):
    transport.script.append(delivery_error())
    e = exporters(transport, max_retries=0)
    e.submit("span", span(1))
    assert e.flush(5) and transport.attempts == 1


def test_retry_after_is_honoured(exporters, transport):
    transport.script.append(delivery_error(retry_after=0.2))
    e = exporters(transport, retry_backoff=0.001, max_retry_delay=5)
    e.submit("span", span(1))
    start = time.monotonic()
    assert e.flush(5)
    assert time.monotonic() - start >= 0.2 and len(transport.spans()) == 1


def test_retry_after_is_capped_by_max_retry_delay(exporters, transport):
    transport.script.append(delivery_error(retry_after=60))
    e = exporters(transport, max_retry_delay=0.05)
    e.submit("span", span(1))
    start = time.monotonic()
    assert e.flush(5)
    assert time.monotonic() - start < 2


def test_unexpected_transport_exception_is_retried_and_worker_survives(exporters, transport):
    transport.script.append(RuntimeError("custom transport bug"))
    e = exporters(transport)
    e.submit("span", span(1))
    assert e.flush(5) and len(transport.spans()) == 1
    e.submit("span", span(2))  # worker still alive afterwards
    assert e.flush(5) and len(transport.spans()) == 2


def test_failing_on_error_callback_does_not_kill_the_worker(exporters, transport):
    def bad_callback(_):
        raise RuntimeError("callback bug")

    transport.script.append(delivery_error(retryable=False))
    cfg = build_config(**BASE)
    e = BatchExporter(transport, cfg, on_error=bad_callback)
    try:
        e.submit("span", span(1))
        assert e.flush(5)
        e.submit("span", span(2))
        assert e.flush(5) and [s["span_id"] for s in transport.spans()] == ["s2"]
    finally:
        e.shutdown(1)


def test_shutdown_drains_queue_and_closes_transport(exporters, transport):
    e = exporters(transport, flush_interval=60)
    for i in range(10):
        e.submit("span", span(i))
    assert e.shutdown(timeout=5) is True
    assert len(transport.spans()) == 10 and transport.closed
    assert e.submit("span", span(99)) is False  # closed
    assert e.shutdown(timeout=1) is True  # idempotent


def test_shutdown_aborts_retry_waits_quickly(exporters, transport):
    transport.script.extend([delivery_error()] * 50)
    e = exporters(transport, retry_backoff=30, max_retry_delay=30, max_retries=5)
    e.submit("span", span(1))
    assert wait_until(lambda: transport.attempts >= 1)
    start = time.monotonic()
    e.shutdown(timeout=0.3)
    assert time.monotonic() - start < 3
    assert e.stats()["lost_items"] == 1


def test_stats_pending_and_counters(exporters, transport):
    transport.gate = threading.Event()
    e = exporters(transport, flush_interval=60, max_batch_size=1)
    e.submit("span", span(1))
    e.submit("span", span(2))
    assert e.stats()["pending"] == 2 and e.stats()["queued"] == 2
    transport.gate.set()
    assert e.flush(5)
    stats = e.stats()
    assert stats["pending"] == 0 and stats["sent_spans"] == 2 and stats["sent_batches"] == 2


def test_worker_restarts_after_fork_reset(exporters, transport):
    e = exporters(transport)
    e.submit("span", span(1))
    assert e.flush(5)
    e._after_fork()  # what happens in a forked child: new locks, no thread, empty queue
    e.submit("span", span(2))
    assert e.flush(5)
    assert [s["span_id"] for s in transport.spans()] == ["s1", "s2"]


def test_many_producer_threads(exporters, transport):
    e = exporters(transport, max_batch_size=50)

    def produce(n):
        for i in range(100):
            e.submit("span", {"span_id": f"{n}-{i}"})

    threads = [threading.Thread(target=produce, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert e.flush(10)
    ids = [s["span_id"] for s in transport.spans()]
    assert len(ids) == 800 == len(set(ids))
