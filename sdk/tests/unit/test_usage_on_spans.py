"""Usage recorded on spans and sent on the wire."""

from types import SimpleNamespace as NS

import pytest

OPENAI = NS(
    model="gpt-4o-2024-08-06",
    usage=NS(
        prompt_tokens=100,
        completion_tokens=40,
        total_tokens=140,
        prompt_tokens_details=NS(cached_tokens=64),
        completion_tokens_details=NS(reasoning_tokens=10),
    ),
)
GEMINI = {
    "modelVersion": "gemini-2.5-flash",
    "usageMetadata": {
        "promptTokenCount": 200,
        "candidatesTokenCount": 50,
        "thoughtsTokenCount": 30,
        "totalTokenCount": 280,
        "cachedContentTokenCount": 128,
    },
}


def one_span(watch, transport, fn):
    with watch.trace("t") as trace, trace.span("llm", kind="llm") as span:
        result = fn(span)
    assert watch.flush(5)
    return result, [x for x in transport.spans() if x["name"] == "llm"][-1]


def test_openai_usage_recorded_and_sent(watch, transport):
    usage, wire = one_span(watch, transport, lambda s: s.record_usage(OPENAI, provider="openai"))
    assert usage.available
    assert (wire["input_tokens"], wire["output_tokens"], wire["total_tokens"]) == (100, 40, 140)
    assert (wire["cached_input_tokens"], wire["reasoning_tokens"]) == (64, 10)
    assert wire["provider"] == "openai" and wire["model"] == "gpt-4o-2024-08-06"
    assert wire["usage_source"] == "openai"
    assert wire["usage_raw"]["prompt_tokens"] == 100 and wire["usage_details"] is None


def test_gemini_usage_recorded_and_sent(watch, transport):
    _, wire = one_span(watch, transport, lambda s: s.record_usage(GEMINI))  # auto-detected
    assert (wire["input_tokens"], wire["output_tokens"], wire["total_tokens"]) == (200, 80, 280)
    assert (wire["cached_input_tokens"], wire["reasoning_tokens"]) == (128, 30)
    assert wire["provider"] == "gemini" and wire["model"] == "gemini-2.5-flash"
    assert wire["usage_raw"]["promptTokenCount"] == 200


def test_missing_usage_is_sent_as_null_never_zero(watch, transport):
    usage, wire = one_span(
        watch, transport, lambda s: s.record_usage({"choices": []}, provider="openai")
    )
    assert usage.available is False
    for key in (
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "cached_input_tokens",
        "reasoning_tokens",
        "usage_source",
        "usage_details",
        "usage_raw",
        "reported_cost_usd",
    ):
        assert wire[key] is None, key


def test_span_without_any_usage_call_has_null_tokens(watch, transport):
    _, wire = one_span(watch, transport, lambda s: None)
    assert wire["input_tokens"] is None and wire["output_tokens"] is None


def test_explicit_provider_and_model_win_over_response(watch, transport):
    _, wire = one_span(
        watch,
        transport,
        lambda s: (s.set_llm(provider="Azure", model="my-deployment"), s.record_usage(OPENAI)),
    )
    assert wire["provider"] == "azure" and wire["model"] == "my-deployment"
    _, wire2 = one_span(watch, transport, lambda s: s.record_usage(OPENAI, model="override"))
    assert wire2["model"] == "override"


def test_latest_record_usage_replaces_earlier_values(watch, transport):
    def both(span):
        span.record_usage(OPENAI)
        span.record_usage({"usage": {"prompt_tokens": 1, "completion_tokens": 2}})

    _, wire = one_span(watch, transport, both)
    assert (wire["input_tokens"], wire["output_tokens"], wire["cached_input_tokens"]) == (
        1,
        2,
        None,
    )


def test_manual_usage_is_marked_manual_and_partial_stays_partial(watch, transport):
    _, wire = one_span(
        watch,
        transport,
        lambda s: s.set_llm(model="m", provider="p", input_tokens=12, cached_input_tokens=0),
    )
    assert wire["input_tokens"] == 12 and wire["output_tokens"] is None
    assert wire["cached_input_tokens"] == 0  # an explicit 0 is kept
    assert wire["usage_source"] == "manual"


@pytest.mark.parametrize("bad", [-1, "x", 1.5, True])
def test_manual_invalid_counts_are_ignored(watch, transport, bad):
    _, wire = one_span(watch, transport, lambda s: s.set_llm(input_tokens=bad, output_tokens=3))
    assert wire["input_tokens"] is None and wire["output_tokens"] == 3


def test_reported_cost_is_kept_separate_and_exact(watch, transport):
    _, wire = one_span(
        watch,
        transport,
        lambda s: s.set_llm(model="m", provider="p", reported_cost_usd="0.00123456"),
    )
    assert wire["reported_cost_usd"] == "0.00123456"
    assert "estimated_cost_usd" not in wire and "cost_usd" not in wire  # SDK never estimates


@pytest.mark.parametrize("bad", [-0.5, "abc", float("nan")])
def test_invalid_reported_cost_is_ignored(watch, transport, bad):
    _, wire = one_span(watch, transport, lambda s: s.set_llm(reported_cost_usd=bad))
    assert wire["reported_cost_usd"] is None


def test_record_usage_never_raises_on_garbage(watch, transport):
    class Hostile:
        def __getattr__(self, name):
            raise RuntimeError("x")

    for garbage in (None, 5, "s", Hostile(), object()):
        _, _ = one_span(watch, transport, lambda s, g=garbage: s.record_usage(g))
    assert len(transport.spans()) == 5
