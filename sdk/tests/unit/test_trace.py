"""Traces, spans, nesting, exceptions, decorators, sampling and fail-safety."""

import contextvars
import logging
import threading
import time
from datetime import datetime

import pytest

from agentwatch import AgentWatch, get_current_span, get_current_trace
from tests.helpers import RecordingTransport


def parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def deliver(watch: AgentWatch) -> None:
    assert watch.flush(5)


# --- basics ---------------------------------------------------------------------------------


def test_trace_with_spans_captures_everything(watch, transport):
    with watch.trace("support-agent", user_id="u1", session_id="s1") as trace:
        trace.set_input("refund policy")
        with trace.span("knowledge-search", kind="tool") as span:
            span.set_input("refund policy")
            time.sleep(0.02)
            span.set_output("30 days")
        with trace.span("llm-response", kind="llm") as span:
            span.set_llm(provider="p", model="m", input_tokens=10, output_tokens=5)
            span.set_output("You have 30 days.")
        trace.set_output("You have 30 days.")
    deliver(watch)

    t = transport.trace("support-agent")
    assert t["status"] == "success" and t["error"] is None
    assert (t["input"], t["output"]) == ("refund policy", "You have 30 days.")
    assert (t["user_id"], t["session_id"], t["agent_name"]) == ("u1", "s1", "support-agent")
    assert len(t["trace_id"]) == 32
    assert parse(t["ended_at"]) >= parse(t["started_at"])
    assert t["duration_ms"] >= 20

    search = transport.span("knowledge-search")
    assert search["trace_id"] == t["trace_id"] and len(search["span_id"]) == 16
    assert search["kind"] == "tool" and search["status"] == "ok"
    assert (search["input"], search["output"]) == ("refund policy", "30 days")
    assert search["duration_ms"] >= 20
    assert parse(search["ended_at"]) >= parse(search["started_at"])
    assert parse(search["started_at"]) >= parse(t["started_at"])

    llm = transport.span("llm-response")
    assert (llm["provider"], llm["model"], llm["input_tokens"], llm["output_tokens"]) == (
        "p",
        "m",
        10,
        5,
    )
    assert t["duration_ms"] >= search["duration_ms"] + llm["duration_ms"] - 1


def test_spans_are_exported_when_they_finish_and_trace_when_it_finishes(watch, transport):
    with watch.trace("t") as trace:
        with trace.span("s"):
            pass
        deliver(watch)
        assert [s["name"] for s in transport.spans()] == ["s"]
        assert transport.traces() == []
    deliver(watch)
    assert len(transport.traces()) == 1


def test_agent_name_defaults_to_trace_name_and_can_be_set(watch, transport):
    with watch.trace("a"):
        pass
    with watch.trace("b", agent_name="support-bot"):
        pass
    deliver(watch)
    assert transport.trace("a")["agent_name"] == "a"
    assert transport.trace("b")["agent_name"] == "support-bot"


def test_metadata_on_trace_and_span_plus_client_defaults(make_watch, transport):
    watch = make_watch(metadata={"service": "bot"}, project="proj", environment="prod")
    with watch.trace("t", metadata={"channel": "web"}) as trace:
        trace.set_metadata("priority", 3).update_metadata({"nested": {"a": [1, 2]}})
        with trace.span("s", metadata={"k": "v"}) as span:
            span.set_metadata("obj", object)
    deliver(watch)
    attrs = transport.trace()["attributes"]
    assert attrs == {"service": "bot", "channel": "web", "priority": 3, "nested": {"a": [1, 2]}}
    assert transport.span("s")["attributes"]["k"] == "v"
    assert isinstance(transport.span("s")["attributes"]["obj"], str)
    payload = transport.payloads[0]
    assert payload["project"] == "proj" and payload["environment"] == "prod"
    assert payload["sdk"]["name"] == "agentwatch-python"


def test_metadata_key_limit(watch, transport):
    with watch.trace("t") as trace:
        for i in range(80):
            trace.set_metadata(f"k{i}", i)
    deliver(watch)
    assert len(transport.trace()["attributes"]) == 50


def test_large_input_output_truncated_and_flagged(make_watch, transport):
    watch = make_watch(max_payload_chars=100)
    with watch.trace("t") as trace:
        trace.set_input("x" * 1000)
        trace.set_output({"a": "y" * 1000})
    deliver(watch)
    t = transport.trace()
    assert len(t["input"]) == 100 and len(t["output"]) <= 100
    assert t["attributes"]["input_truncated"] is True
    assert t["attributes"]["output_truncated"] is True


def test_structured_input_is_json(watch, transport):
    with watch.trace("t") as trace:
        trace.set_input({"messages": [{"role": "user", "content": "hi"}]})
    deliver(watch)
    assert transport.trace()["input"] == '{"messages": [{"role": "user", "content": "hi"}]}'


def test_capture_io_false_never_records_inputs_or_outputs(make_watch, transport):
    watch = make_watch(capture_io=False)
    with watch.trace("t", input="secret") as trace:
        trace.set_output("secret")
        with trace.span("s", input="secret") as span:
            span.set_output("secret")
    deliver(watch)
    for rec in (*transport.traces(), *transport.spans()):
        assert rec["input"] is None and rec["output"] is None


def test_set_llm_ignores_invalid_values_instead_of_inventing_zero(watch, transport):
    with watch.trace("t") as trace, trace.span("s", kind="llm") as span:
        span.set_llm(input_tokens=-5, output_tokens=7)
    deliver(watch)
    s = transport.span("s")
    assert s["input_tokens"] is None  # invalid -> unavailable, not clamped to 0
    assert s["output_tokens"] == 7 and s["model"] is None


def test_invalid_kind_falls_back_to_other_with_warning(watch, transport, caplog):
    with caplog.at_level(logging.WARNING, logger="agentwatch"):
        with watch.trace("t") as trace, trace.span("s", kind="banana"):
            pass
    deliver(watch)
    assert transport.span("s")["kind"] == "other" and "banana" in caplog.text


def test_unnamed_and_overlong_names(watch, transport):
    with watch.trace("") as trace, trace.span("n" * 500):
        pass
    deliver(watch)
    assert transport.trace()["name"] == "unnamed"
    assert len(transport.spans()[0]["name"]) == 200


# --- nesting --------------------------------------------------------------------------------


def test_nested_spans_link_to_their_parents(watch, transport):
    with watch.trace("t") as trace:
        with trace.span("root-1"):
            with trace.span("child"):
                with trace.span("grandchild"):
                    pass
            with trace.span("child-2"):
                pass
        with trace.span("root-2"):
            pass
    deliver(watch)
    ids = {s["name"]: s["span_id"] for s in transport.spans()}
    parent = {s["name"]: s["parent_span_id"] for s in transport.spans()}
    assert parent == {
        "root-1": None,
        "child": ids["root-1"],
        "grandchild": ids["child"],
        "child-2": ids["root-1"],
        "root-2": None,
    }
    assert len(set(ids.values())) == 5
    assert {s["trace_id"] for s in transport.spans()} == {transport.trace()["trace_id"]}


def test_span_span_creates_explicit_child_and_parent_argument(watch, transport):
    with watch.trace("t") as trace:
        outer = trace.span("outer").start()
        child = outer.span("explicit-child")
        with child:
            pass
        sibling = trace.span("explicit-parent", parent=outer)
        with sibling:
            pass
        outer.end()
    deliver(watch)
    outer_id = transport.span("outer")["span_id"]
    assert transport.span("explicit-child")["parent_span_id"] == outer_id
    assert transport.span("explicit-parent")["parent_span_id"] == outer_id


def test_current_trace_and_span_inside_and_after(watch):
    assert get_current_trace() is None and get_current_span() is None
    with watch.trace("t") as trace:
        assert get_current_trace() is trace and get_current_span() is None
        with trace.span("a") as a:
            assert get_current_span() is a
            with trace.span("b") as b:
                assert get_current_span() is b
            assert get_current_span() is a
        assert get_current_span() is None
    assert get_current_trace() is None


def test_watch_span_helper_uses_active_trace(watch, transport):
    def helper():
        with watch.span("helper-step", kind="tool"):
            return 42

    with watch.trace("t"):
        assert helper() == 42
    deliver(watch)
    assert transport.span("helper-step")["trace_id"] == transport.trace()["trace_id"]


def test_watch_span_outside_a_trace_is_a_harmless_noop(watch, transport):
    with watch.span("orphan") as span:
        span.set_input("x").set_output("y")
        result = 1 + 1
    deliver(watch)
    assert result == 2 and transport.spans() == [] and watch.stats()["queued"] == 0


def test_inner_trace_gets_its_own_spans(watch, transport):
    with watch.trace("outer") as outer:
        with outer.span("outer-span"):
            with watch.trace("inner") as inner:
                with inner.span("inner-span"):
                    pass
    deliver(watch)
    inner_span = transport.span("inner-span")
    assert inner_span["trace_id"] == transport.trace("inner")["trace_id"]
    assert inner_span["parent_span_id"] is None


def test_ended_span_is_not_used_as_parent(watch, transport):
    with watch.trace("t") as trace:
        a = trace.span("a").start()
        b = trace.span("b").start()
        a.end()  # out of order: a ends before its child b
        b.end()
        with trace.span("c"):
            pass
    deliver(watch)
    assert transport.span("b")["parent_span_id"] == transport.span("a")["span_id"]
    assert transport.span("c")["parent_span_id"] is None


def test_open_spans_are_closed_when_trace_ends(watch, transport):
    with watch.trace("t") as trace:
        trace.span("leaked").start()
        trace.span("leaked-inner").start()
    deliver(watch)
    for name in ("leaked", "leaked-inner"):
        s = transport.span(name)
        assert s["status"] == "ok" and s["attributes"]["auto_closed"] is True
    assert get_current_span() is None


def test_span_ending_after_its_trace_is_still_exported(watch, transport):
    trace = watch.trace("t").start()
    span = trace.span("late").start()
    trace.end()
    span.end()  # already auto-closed: second end is ignored
    deliver(watch)
    assert len(transport.spans()) == 1


def test_manual_start_and_end_and_idempotent_end(watch, transport):
    trace = watch.trace("manual").start()
    span = trace.span("s").start()
    span.end()
    span.end()
    trace.end()
    trace.end()
    deliver(watch)
    assert len(transport.traces()) == 1 and len(transport.spans()) == 1


def test_end_without_start_still_records(watch, transport):
    watch.trace("never-started").end()
    deliver(watch)
    assert transport.trace()["duration_ms"] is not None


# --- exceptions -----------------------------------------------------------------------------


def test_exception_in_span_is_recorded_and_reraised_unchanged(watch, transport):
    original = ValueError("bad refund id")
    with pytest.raises(ValueError) as caught:
        with watch.trace("t") as trace:
            with trace.span("lookup") as span:
                span.set_input("id-1")
                raise original
    assert caught.value is original
    deliver(watch)
    s = transport.span("lookup")
    assert s["status"] == "error" and s["input"] == "id-1"
    assert s["error"]["type"] == "ValueError" and s["error"]["message"] == "bad refund id"
    assert (
        "Traceback" in s["error"]["stack_trace"] and "raise original" in s["error"]["stack_trace"]
    )
    t = transport.trace()
    assert t["status"] == "error" and t["error"]["type"] == "ValueError"
    assert s["duration_ms"] is not None and t["duration_ms"] is not None


def test_handled_span_error_does_not_fail_the_trace(watch, transport):
    with watch.trace("t") as trace:
        try:
            with trace.span("flaky"):
                raise LookupError("nope")
        except LookupError:
            pass
        with trace.span("fallback"):
            pass
    deliver(watch)
    assert transport.span("flaky")["status"] == "error"
    assert transport.span("fallback")["status"] == "ok"
    assert transport.trace()["status"] == "success"


def test_custom_exception_type_is_qualified(watch, transport):
    class AppError(Exception):
        pass

    with pytest.raises(AppError):
        with watch.trace("t"):
            raise AppError("x")
    deliver(watch)
    assert transport.trace()["error"]["type"].endswith("AppError")
    assert "." in transport.trace()["error"]["type"]


def test_keyboard_interrupt_is_recorded_and_propagates(watch, transport):
    with pytest.raises(KeyboardInterrupt):
        with watch.trace("t") as trace, trace.span("s"):
            raise KeyboardInterrupt
    deliver(watch)
    assert transport.span("s")["error"]["type"] == "KeyboardInterrupt"


def test_exception_in_nested_spans_marks_every_level(watch, transport):
    with pytest.raises(RuntimeError):
        with watch.trace("t") as trace:
            with trace.span("outer"):
                with trace.span("inner"):
                    raise RuntimeError("deep")
    deliver(watch)
    assert transport.span("inner")["status"] == "error"
    assert transport.span("outer")["status"] == "error"
    assert transport.trace()["status"] == "error"


def test_record_exception_marks_failure_without_raising(watch, transport):
    with watch.trace("t") as trace:
        with trace.span("s") as span:
            span.record_exception(ValueError("soft failure"))
        trace.set_error("trace-level problem")
    deliver(watch)
    assert transport.span("s")["status"] == "error"
    assert transport.span("s")["error"]["message"] == "soft failure"
    assert transport.trace()["status"] == "error"
    assert transport.trace()["error"] == {
        "type": "Error",
        "message": "trace-level problem",
        "stack_trace": None,
    }


def test_context_is_restored_after_exception(watch):
    with pytest.raises(ValueError):
        with watch.trace("t") as trace, trace.span("s"):
            raise ValueError
    assert get_current_span() is None and get_current_trace() is None


# --- decorators -----------------------------------------------------------------------------


def test_decorators_sync(watch, transport):
    @watch.spanned("lookup", kind="tool", capture_input=True, capture_output=True)
    def lookup(q, limit=3):
        return {"hits": [q] * limit}

    @watch.traced("agent", capture_input=True)
    def agent(question):
        return lookup(question, limit=2)

    assert agent("refund") == {"hits": ["refund", "refund"]}
    deliver(watch)
    assert transport.trace("agent")["input"] == '{"args": ["refund"], "kwargs": {}}'
    s = transport.span("lookup")
    assert s["kind"] == "tool" and s["parent_span_id"] is None
    assert s["trace_id"] == transport.trace()["trace_id"]
    assert s["input"] == '{"args": ["refund"], "kwargs": {"limit": 2}}'
    assert s["output"] == '{"hits": ["refund", "refund"]}'


def test_bare_decorators_use_function_name_and_keep_metadata(watch, transport):
    @watch.traced
    def my_agent():
        """doc"""
        return watch_helper()

    @watch.spanned
    def watch_helper():
        return 1

    assert my_agent() == 1 and my_agent.__name__ == "my_agent" and my_agent.__doc__ == "doc"
    deliver(watch)
    assert transport.trace("my_agent") and transport.span("watch_helper")


def test_decorator_records_and_reraises_exceptions(watch, transport):
    @watch.traced("agent")
    def boom():
        raise KeyError("k")

    with pytest.raises(KeyError):
        boom()
    deliver(watch)
    assert transport.trace()["status"] == "error"


def test_input_not_captured_by_default(watch, transport):
    @watch.traced("agent")
    def agent(secret):
        return secret

    agent("hunter2")
    deliver(watch)
    assert transport.trace()["input"] is None and transport.trace()["output"] is None


def test_generator_functions_are_left_alone_with_warning(watch, transport, caplog):
    with caplog.at_level(logging.WARNING, logger="agentwatch"):

        @watch.traced("gen")
        def gen():
            yield 1

    assert list(gen()) == [1] and "generator" in caplog.text
    deliver(watch)
    assert transport.traces() == []


# --- sampling, disabled, fail-safety ----------------------------------------------------------


def test_sample_rate_zero_records_nothing_but_code_runs(make_watch, transport):
    watch = make_watch(sample_rate=0.0)
    with watch.trace("t") as trace, trace.span("s") as span:
        span.set_output("x")
        value = 7
    deliver(watch)
    assert value == 7 and transport.payloads == [] and watch.stats()["queued"] == 0


def test_sample_rate_is_a_fraction(make_watch, transport):
    watch = make_watch(sample_rate=0.5)
    for _ in range(400):
        with watch.trace("t"):
            pass
    deliver(watch)
    assert 100 < len(transport.traces()) < 300  # ~200 expected


def test_unsampled_trace_spans_are_dropped_together(make_watch, transport, monkeypatch):
    watch = make_watch(sample_rate=0.5)
    monkeypatch.setattr("agentwatch.client.random.random", lambda: 0.9)  # not sampled
    with watch.trace("dropped") as trace, trace.span("s"):
        pass
    monkeypatch.setattr("agentwatch.client.random.random", lambda: 0.1)  # sampled
    with watch.trace("kept") as trace, trace.span("s2"):
        pass
    deliver(watch)
    assert [t["name"] for t in transport.traces()] == ["kept"]
    assert [s["name"] for s in transport.spans()] == ["s2"]


def test_disabled_client_is_a_working_noop(make_watch, transport):
    watch = make_watch(enabled=False)
    with watch.trace("t") as trace, trace.span("s") as span:
        span.set_input("x")
        result = "ran"
    assert result == "ran" and watch.stats() == {} and watch.flush() and watch.shutdown()
    assert transport.payloads == [] and not watch.enabled


def test_internal_failures_never_reach_user_code(make_watch, transport, monkeypatch):
    watch = make_watch()

    def explode(*a, **k):
        raise RuntimeError("sdk bug")

    monkeypatch.setattr("agentwatch.trace._utils.to_text", explode)
    monkeypatch.setattr("agentwatch.trace._utils.exception_info", explode)
    monkeypatch.setattr(watch._exporter, "submit", explode)
    with pytest.raises(ZeroDivisionError):  # the user's own error still propagates unchanged
        with watch.trace("t") as trace:
            trace.set_input("x")
            trace.set_output("y")
            with trace.span("s") as span:
                span.set_input({"a": 1})
                _ = 1 / 0
    with watch.trace("ok") as trace:  # and normal flow is unaffected
        trace.set_input("x")


def test_shutdown_client_still_runs_user_code(watch, transport):
    watch.shutdown()
    with watch.trace("t") as trace, trace.span("s"):
        result = 5
    assert result == 5 and transport.payloads == []


# --- threads ---------------------------------------------------------------------------------


def test_concurrent_traces_in_threads_stay_separate(watch, transport):
    def work(i):
        with watch.trace(f"t{i}") as trace:
            with trace.span(f"s{i}"):
                time.sleep(0.01)
                with trace.span(f"c{i}"):
                    pass

    threads = [threading.Thread(target=work, args=(i,)) for i in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    deliver(watch)
    traces = {t["name"]: t["trace_id"] for t in transport.traces()}
    assert len(traces) == 10
    for i in range(10):
        s, c = transport.span(f"s{i}"), transport.span(f"c{i}")
        assert s["trace_id"] == c["trace_id"] == traces[f"t{i}"]
        assert c["parent_span_id"] == s["span_id"]


def test_plain_thread_does_not_inherit_context_but_copy_context_does(watch, transport):
    results = {}

    def plain():
        with watch.span("in-plain-thread"):
            results["plain"] = get_current_trace()

    def copied():
        with watch.span("in-copied-context"):
            pass

    with watch.trace("t"):
        t1 = threading.Thread(target=plain)
        ctx = contextvars.copy_context()
        t2 = threading.Thread(target=lambda: ctx.run(copied))
        t1.start()
        t1.join()
        t2.start()
        t2.join()
    deliver(watch)
    assert results["plain"] is None
    assert [s["name"] for s in transport.spans()] == ["in-copied-context"]


def test_transport_value_type_is_recordingtransport(transport):
    assert isinstance(transport, RecordingTransport)
