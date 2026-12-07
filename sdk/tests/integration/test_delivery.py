"""End-to-end delivery over real HTTP to a local server that stands in for the backend."""

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from agentwatch import AgentWatch
from tests.helpers import free_port, wait_until

pytestmark = pytest.mark.integration

SDK_DIR = Path(__file__).resolve().parents[2]
FAST = dict(flush_interval=0.02, retry_backoff=0.01, max_retry_delay=0.05, timeout=1.0)


@pytest.fixture
def make_client(backend):
    clients = []

    def _make(url=None, **kw):
        opts = {**FAST, "api_key": "aw_test_key_123", "endpoint": url or backend.url, **kw}
        c = AgentWatch(**opts)
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.shutdown(timeout=1)


def run_support_agent(watch):
    """The scenario from the SDK docs: search tool, LLM call, a handled failure."""
    with watch.trace(
        "customer-support-agent", user_id="u-1", metadata={"channel": "chat"}
    ) as trace:
        trace.set_input("refund policy")
        with trace.span("knowledge-search", kind="tool") as span:
            span.set_input("refund policy")
            time.sleep(0.02)
            span.set_output("Refunds within 30 days.")
        try:
            with trace.span("crm-lookup", kind="api"):
                raise ConnectionError("crm unavailable")
        except ConnectionError:
            pass
        with trace.span("llm-response", kind="llm") as span:
            span.set_llm(provider="demo", model="m1", input_tokens=100, output_tokens=20)
            span.set_output("You can get a refund within 30 days.")
        trace.set_output("You can get a refund within 30 days.")


def test_traces_and_spans_reach_the_backend(make_client, backend):
    watch = make_client(project="support", environment="test")
    run_support_agent(watch)
    assert watch.flush(5)

    assert len(backend.requests) == 1
    request = backend.requests[0]
    assert request["path"] == "/api/v1/ingest/batch"
    assert request["headers"]["x-agentwatch-key"] == "aw_test_key_123"
    assert request["headers"]["content-type"] == "application/json"
    assert request["headers"]["user-agent"].startswith("agentwatch-python/")
    body = request["body"]
    assert (body["project"], body["environment"]) == ("support", "test")

    (trace,) = backend.traces()
    assert trace["name"] == "customer-support-agent" and trace["status"] == "success"
    assert trace["input"] == "refund policy" and trace["user_id"] == "u-1"
    assert trace["attributes"] == {"channel": "chat"}
    spans = {s["name"]: s for s in backend.spans()}
    assert set(spans) == {"knowledge-search", "crm-lookup", "llm-response"}
    assert {s["trace_id"] for s in spans.values()} == {trace["trace_id"]}
    assert spans["crm-lookup"]["status"] == "error"
    assert spans["crm-lookup"]["error"]["type"] == "ConnectionError"
    assert spans["llm-response"]["output_tokens"] == 20 and spans["llm-response"]["model"] == "m1"
    assert spans["knowledge-search"]["duration_ms"] >= 20
    assert watch.stats()["sent_spans"] == 3 and watch.stats()["lost_items"] == 0


def test_nested_structure_survives_the_wire(make_client, backend):
    watch = make_client()
    with watch.trace("t") as trace:
        with trace.span("outer"):
            with trace.span("inner"):
                pass
    assert watch.flush(5)
    spans = {s["name"]: s for s in backend.spans()}
    assert spans["inner"]["parent_span_id"] == spans["outer"]["span_id"]
    assert spans["outer"]["parent_span_id"] is None


def test_retries_5xx_then_delivers_exactly_the_same_data(make_client, backend):
    backend.respond(500, 503)
    watch = make_client()
    run_support_agent(watch)
    assert watch.flush(5)
    assert len(backend.requests) == 3
    assert backend.bodies()[0] == backend.bodies()[2]  # same batch re-sent
    stats = watch.stats()
    assert stats["retries"] == 2 and stats["sent_spans"] == 3 and stats["failed_batches"] == 0


def test_429_retry_after_is_respected(make_client, backend):
    backend.respond((429, {"Retry-After": "0.2"}))
    watch = make_client(max_retry_delay=5)
    with watch.trace("t"):
        pass
    assert watch.flush(5)
    first, second = backend.requests
    assert second["time"] - first["time"] >= 0.2


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failure_is_not_retried_and_never_breaks_the_app(make_client, backend, status, caplog):
    backend.respond(status)
    errors = []
    watch = make_client(on_error=errors.append)
    result = []
    with watch.trace("t"):  # user code runs normally
        result.append("ran")
    assert watch.flush(5)
    assert result == ["ran"] and len(backend.requests) == 1
    assert len(errors) == 1 and errors[0].status_code == status
    assert "authentication failed" in str(errors[0]) and not errors[0].retryable
    assert watch.stats()["lost_items"] == 1
    assert "aw_test_key_123" not in caplog.text and "aw_test_key_123" not in str(errors[0])


def test_client_errors_other_than_auth_are_dropped_without_retry(make_client, backend):
    backend.respond(422)
    watch = make_client()
    with watch.trace("t"):
        pass
    assert watch.flush(5)
    assert len(backend.requests) == 1 and watch.stats()["failed_batches"] == 1


def test_backend_down_does_not_break_or_block_the_app(make_client):
    watch = make_client(url=f"http://127.0.0.1:{free_port()}", max_retries=2)
    start = time.monotonic()
    for _ in range(20):
        with watch.trace("t") as trace, trace.span("s"):
            pass
    assert time.monotonic() - start < 0.5  # instrumentation never waits for the network
    assert watch.flush(10)
    stats = watch.stats()
    assert stats["sent_spans"] == 0 and stats["lost_items"] == 40 and stats["retries"] >= 2


def test_slow_backend_times_out_and_is_non_blocking(make_client, backend):
    backend.delay = 1.0
    watch = make_client(timeout=0.2, max_retries=1)
    start = time.monotonic()
    with watch.trace("t") as trace, trace.span("s"):
        pass
    assert time.monotonic() - start < 0.2
    assert watch.flush(10)
    stats = watch.stats()
    assert stats["failed_batches"] == 1 and stats["retries"] == 1 and stats["sent_batches"] == 0


def test_recovers_after_an_outage(make_client, backend):
    backend.respond(500, 500, 500, 500, 500)
    watch = make_client(max_retries=1)
    with watch.trace("lost"):
        pass
    assert watch.flush(5)
    assert watch.stats()["lost_items"] == 1
    backend.script.clear()
    with watch.trace("delivered"):
        pass
    assert watch.flush(5)
    assert [t["name"] for t in backend.traces()][-1] == "delivered"


def test_high_volume_is_batched_and_nothing_is_lost_or_duplicated(make_client, backend):
    watch = make_client(max_batch_size=100, flush_interval=0.05)
    for i in range(250):
        with watch.trace(f"t{i}") as trace, trace.span(f"s{i}"):
            pass
    assert watch.flush(10)
    assert len(backend.requests) < 20  # batched, not one request per item
    assert all(len(b["spans"]) + len(b["traces"]) <= 100 for b in backend.bodies())
    ids = [s["span_id"] for s in backend.spans()]
    assert len(ids) == 250 == len(set(ids)) and len(backend.traces()) == 250


def test_context_manager_exit_flushes_pending_telemetry(backend):
    with AgentWatch(api_key="k", endpoint=backend.url, flush_interval=60) as watch:
        with watch.trace("t"):
            pass
        assert backend.requests == []  # still buffered
    assert len(backend.traces()) == 1


def test_json_unfriendly_values_do_not_break_delivery(make_client, backend):
    class Weird:
        pass

    watch = make_client()
    with watch.trace("t", metadata={"obj": Weird(), "nan": float("nan"), "bytes": b"xx"}) as trace:
        trace.set_input({"set": {1, 2}, "cycle": None})
        trace.set_output(Weird())
    assert watch.flush(5)
    assert backend.traces()[0]["attributes"]["nan"] == "nan"
    assert backend.traces()[0]["status"] == "success"


def test_unreadable_api_response_body_is_ignored(make_client, backend):
    backend.respond(200)
    watch = make_client()
    with watch.trace("t"):
        pass
    assert watch.flush(5) and watch.stats()["sent_traces"] == 1


def test_example_script_runs_end_to_end(backend):
    env = {
        **os.environ,
        "AGENTWATCH_API_KEY": "aw_example_key",
        "AGENTWATCH_ENDPOINT": backend.url,
        "PYTHONPATH": str(SDK_DIR),
    }
    result = subprocess.run(
        [sys.executable, str(SDK_DIR / "examples" / "customer_support_agent.py")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=SDK_DIR,
    )
    assert result.returncode == 0, result.stderr
    assert "refund" in result.stdout.lower()
    assert wait_until(lambda: len(backend.traces()) == 3)
    assert {t["name"] for t in backend.traces()} == {
        "customer-support-agent",
        "customer-support-agent-async",
    }
    assert len(backend.spans()) == 6
    assert any(s["status"] == "error" for s in backend.spans())  # the missing-document lookup
    assert all(r["headers"]["x-agentwatch-key"] == "aw_example_key" for r in backend.requests)
    assert "aw_example_key" not in result.stdout + result.stderr


def test_telemetry_is_flushed_at_interpreter_exit_without_explicit_shutdown(backend):
    script = textwrap.dedent(
        f"""
        from agentwatch import AgentWatch
        watch = AgentWatch(api_key="k", endpoint={backend.url!r}, flush_interval=60)
        with watch.trace("exits-without-flush") as trace, trace.span("s"):
            pass
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=SDK_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(SDK_DIR)},
    )
    assert result.returncode == 0, result.stderr
    assert [t["name"] for t in backend.traces()] == ["exits-without-flush"]
    assert len(backend.spans()) == 1


def test_application_exit_is_not_delayed_by_a_dead_backend():
    script = textwrap.dedent(
        f"""
        from agentwatch import AgentWatch
        watch = AgentWatch(api_key="k", endpoint="http://127.0.0.1:{free_port()}",
                           shutdown_timeout=1.0, max_retries=5, retry_backoff=10)
        with watch.trace("t"):
            pass
        """
    )
    start = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=SDK_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(SDK_DIR)},
    )
    assert result.returncode == 0, result.stderr
    assert time.monotonic() - start < 8  # bounded by shutdown_timeout, not by retry backoff


def test_fake_backend_helper_is_not_leaking_requests_between_tests(backend):
    assert backend.requests == []


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
def test_forked_child_process_delivers_its_own_telemetry(backend):
    script = textwrap.dedent(
        f"""
        import os, sys, warnings
        warnings.simplefilter("ignore")
        from agentwatch import AgentWatch
        watch = AgentWatch(api_key="k", endpoint={backend.url!r}, flush_interval=0.05)
        with watch.trace("parent-before-fork"):
            pass
        assert watch.flush(5)               # worker thread is now running in the parent
        pid = os.fork()
        if pid == 0:
            code = 1
            try:
                with watch.trace("child") as t, t.span("child-span"):
                    pass
                code = 0 if watch.flush(5) else 2
            finally:
                os._exit(code)
        _, status = os.waitpid(pid, 0)
        with watch.trace("parent-after-fork"):
            pass
        assert watch.flush(5)
        sys.exit(os.waitstatus_to_exitcode(status))
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=SDK_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(SDK_DIR)},
    )
    assert result.returncode == 0, result.stderr
    names = sorted(t["name"] for t in backend.traces())
    assert names == ["child", "parent-after-fork", "parent-before-fork"]  # each exactly once
    assert [s["name"] for s in backend.spans()] == ["child-span"]
