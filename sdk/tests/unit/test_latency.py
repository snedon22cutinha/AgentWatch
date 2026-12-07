"""Latency: perf_counter based, trace duration measured independently of span durations."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest


def parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


async def test_parallel_spans_do_not_add_up_to_the_trace_duration(watch, transport):
    async def work(trace, name):
        async with trace.span(name, kind="tool"):
            await asyncio.sleep(0.15)

    async with watch.trace("t") as trace:
        await asyncio.gather(*(work(trace, f"s{i}") for i in range(4)))
    assert await watch.aflush(5)
    t = transport.trace()
    span_sum = sum(s["duration_ms"] for s in transport.spans())
    assert span_sum >= 4 * 150 * 0.95  # four overlapping 150 ms spans
    assert 140 <= t["duration_ms"] < span_sum / 2  # trace is wall time, ~150 ms, not ~600 ms


def test_sequential_spans_and_gaps_are_included_in_trace_duration(watch, transport):
    with watch.trace("t") as trace:
        with trace.span("a"):
            time.sleep(0.05)
        time.sleep(0.05)  # work outside any span still counts towards the trace
        with trace.span("b"):
            time.sleep(0.05)
    assert watch.flush(5)
    t = transport.trace()
    span_sum = sum(s["duration_ms"] for s in transport.spans())
    assert t["duration_ms"] >= span_sum + 45  # the 50 ms gap is part of the trace


def test_each_kind_gets_its_own_duration(watch, transport):
    with watch.trace("t") as trace:
        with trace.span("search", kind="tool"):
            time.sleep(0.03)
        with trace.span("http-call", kind="api"):
            time.sleep(0.06)
        with trace.span("model", kind="llm"):
            time.sleep(0.09)
    assert watch.flush(5)
    d = {s["kind"]: s["duration_ms"] for s in transport.spans()}
    assert 28 <= d["tool"] < d["api"] < d["llm"]


def test_duration_comes_from_perf_counter(watch, transport, monkeypatch):
    class FakeTime:
        def __init__(self):
            self.now = 1000.0

        def perf_counter(self):
            value = self.now
            self.now += 0.25  # every reading advances the fake clock by 250 ms
            return value

    monkeypatch.setattr("agentwatch.trace.time", FakeTime())
    with watch.trace("t") as trace, trace.span("s"):
        pass
    assert watch.flush(5)
    # start/end readings are consecutive: span = 250 ms, trace = 750 ms
    assert transport.span("s")["duration_ms"] == pytest.approx(250.0)
    assert transport.trace()["duration_ms"] == pytest.approx(750.0)


def test_wall_clock_jumping_backwards_does_not_corrupt_durations(watch, transport, monkeypatch):
    base = datetime(2026, 1, 1, tzinfo=UTC)
    readings = iter([base, base - timedelta(hours=1), base - timedelta(hours=2)] * 10)
    monkeypatch.setattr("agentwatch.trace._utils.utcnow", lambda: next(readings))
    with watch.trace("t") as trace:
        with trace.span("s"):
            time.sleep(0.03)
    assert watch.flush(5)
    for rec in (transport.trace(), transport.span("s")):
        assert rec["duration_ms"] >= 0
        assert parse(rec["ended_at"]) >= parse(rec["started_at"])  # derived from the duration
    assert transport.span("s")["duration_ms"] >= 28


def test_running_duration_is_available_before_the_span_ends(watch):
    with watch.trace("t") as trace:
        span = trace.span("s").start()
        assert span.duration_ms is not None and span.duration_ms >= 0
        time.sleep(0.02)
        running = span.duration_ms
        span.end()
        assert span.duration_ms >= running >= 18
        final = span.duration_ms
        time.sleep(0.02)
        assert span.duration_ms == final  # frozen once ended


def test_unstarted_span_has_no_duration(watch):
    assert watch.trace("t").span("s").duration_ms is None
