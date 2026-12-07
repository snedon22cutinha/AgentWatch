"""Async applications: async with, tasks, gather, cancellation, decorators."""

import asyncio

import pytest

from agentwatch import get_current_span, get_current_trace


async def deliver(watch) -> None:
    assert await watch.aflush(5)


async def test_async_trace_and_nested_spans(watch, transport):
    async with watch.trace("t") as trace:
        trace.set_input("q")
        async with trace.span("a", kind="tool") as a:
            await asyncio.sleep(0.01)
            async with trace.span("b") as b:
                await asyncio.sleep(0.01)
                assert get_current_span() is b
            assert get_current_span() is a
        trace.set_output("done")
    await deliver(watch)
    spans = {s["name"]: s for s in transport.spans()}
    assert spans["b"]["parent_span_id"] == spans["a"]["span_id"]
    assert spans["a"]["parent_span_id"] is None and spans["a"]["duration_ms"] >= 10
    assert transport.trace()["output"] == "done" and get_current_trace() is None


async def test_gather_children_share_parent_and_get_distinct_ids(watch, transport):
    async def child(i):
        async with watch.span(f"child-{i}", kind="tool"):
            await asyncio.sleep(0.01 * (3 - i))

    async with watch.trace("t") as trace:
        async with trace.span("fan-out"):
            await asyncio.gather(*(child(i) for i in range(3)))
    await deliver(watch)
    parent = transport.span("fan-out")["span_id"]
    kids = [transport.span(f"child-{i}") for i in range(3)]
    assert {k["parent_span_id"] for k in kids} == {parent}
    assert len({k["span_id"] for k in kids}) == 3


async def test_concurrent_traces_in_tasks_are_isolated(watch, transport):
    async def run(i):
        async with watch.trace(f"t{i}") as trace:
            await asyncio.sleep(0.01)
            async with trace.span(f"s{i}"):
                await asyncio.sleep(0.01)

    await asyncio.gather(*(run(i) for i in range(8)))
    await deliver(watch)
    traces = {t["name"]: t["trace_id"] for t in transport.traces()}
    assert len(traces) == 8
    for i in range(8):
        assert transport.span(f"s{i}")["trace_id"] == traces[f"t{i}"]


async def test_async_exception_recorded_and_reraised(watch, transport):
    with pytest.raises(ValueError, match="async boom"):
        async with watch.trace("t") as trace:
            async with trace.span("s"):
                await asyncio.sleep(0)
                raise ValueError("async boom")
    await deliver(watch)
    assert transport.span("s")["error"]["message"] == "async boom"
    assert transport.trace()["status"] == "error"
    assert get_current_span() is None


async def test_cancellation_is_recorded_and_propagates(watch, transport):
    started = asyncio.Event()

    async def slow():
        async with watch.trace("t") as trace:
            async with trace.span("waiting"):
                started.set()
                await asyncio.sleep(10)

    task = asyncio.create_task(slow())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await deliver(watch)
    assert transport.span("waiting")["status"] == "error"
    assert transport.span("waiting")["error"]["type"] == "asyncio.exceptions.CancelledError"


async def test_async_decorators(watch, transport):
    @watch.spanned("fetch", kind="api", capture_output=True)
    async def fetch(x):
        await asyncio.sleep(0.01)
        return x * 2

    @watch.traced("agent", capture_input=True)
    async def agent(x):
        return await fetch(x)

    assert await agent(21) == 42
    await deliver(watch)
    assert transport.span("fetch")["output"] == "42"
    assert transport.span("fetch")["kind"] == "api"
    assert transport.trace("agent")["input"] == '{"args": [21], "kwargs": {}}'


async def test_async_decorator_exception(watch, transport):
    @watch.traced("agent")
    async def agent():
        raise OSError("disk")

    with pytest.raises(OSError):
        await agent()
    await deliver(watch)
    assert transport.trace()["error"]["type"] == "OSError"


async def test_sync_and_async_spans_mix(watch, transport):
    async with watch.trace("t") as trace:
        with trace.span("sync-inside-async"):
            await asyncio.sleep(0)
        async with trace.span("async-one"):
            pass
    await deliver(watch)
    assert {s["name"] for s in transport.spans()} == {"sync-inside-async", "async-one"}


async def test_to_thread_keeps_trace_context(watch, transport):
    def blocking():
        with watch.span("in-thread"):
            pass

    async with watch.trace("t"):
        await asyncio.to_thread(blocking)  # asyncio.to_thread copies the context
    await deliver(watch)
    assert transport.span("in-thread")["trace_id"] == transport.trace()["trace_id"]
