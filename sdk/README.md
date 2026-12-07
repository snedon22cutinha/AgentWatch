# agentwatch (Python SDK)

Instrument an AI application and send traces to an AgentWatch backend with a few lines of code.

```python
from agentwatch import AgentWatch

watch = AgentWatch(api_key="aw_...", endpoint="http://localhost:8000")

with watch.trace("customer-support-agent", user_id="customer-42") as trace:
    trace.set_input("refund policy")

    with trace.span("knowledge-search", kind="tool") as span:
        context = search_documents("refund policy")
        span.set_output(context)

    with trace.span("llm-response", kind="llm") as span:
        answer, usage = generate_answer(context)
        span.set_llm(model="my-model", input_tokens=usage.input, output_tokens=usage.output)
        span.set_output(answer)

    trace.set_output(answer)
```

Runnable end-to-end example (stubbed knowledge base and LLM, no external services):
[`examples/customer_support_agent.py`](examples/customer_support_agent.py)
(`python examples/customer_support_agent.py --console` prints what would be sent).

## Install (development)

```bash
cd sdk
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

Requires Python 3.11+. The only runtime dependency is `httpx`.

## What gets captured

| | Trace | Span |
|---|---|---|
| ID, name, start/end time, duration | ✅ | ✅ (+ parent span ID) |
| Input / output | `set_input`, `set_output` | `set_input`, `set_output` |
| Status | success / error | ok / error |
| Error details (type, message, stack trace) | ✅ | ✅ |
| Custom metadata | `metadata=`, `set_metadata`, `update_metadata` | same |
| Agent name, user ID, session ID | `agent_name=`, `user_id=`, `session_id=` | – |
| Kind | – | `agent`, `llm`, `tool`, `api`, `chain`, `other` |
| Model, provider, token usage | – | `span.record_usage(response, provider=...)` or `span.set_llm(...)` (cost is estimated by the backend) |

Durations use a monotonic clock; timestamps are UTC.

## Token usage and latency

```python
with trace.span("llm", kind="llm") as span:
    response = openai_client.chat.completions.create(...)  # or a Gemini response
    span.record_usage(
        response, provider="openai", model="gpt-x"
    )  # provider optional: auto-detected
```

`record_usage` / `agentwatch.extract_usage` read the usage the provider actually returned:
OpenAI (`prompt_tokens`/`completion_tokens`/`total_tokens`, Responses-API names, cached and
reasoning details) and Gemini (`promptTokenCount`/`candidatesTokenCount`/`totalTokenCount`,
cached, thoughts, tool-use, per-modality; SDK objects or REST dicts). Input and output are kept
separate. **Nothing is invented**: if the response has no usage, tokens stay `None` (unavailable),
not `0`. Normalisation: `input_tokens` includes cached tokens; `output_tokens` includes
reasoning tokens (Gemini `thoughtsTokenCount` is added to `candidatesTokenCount`).
`set_llm(..., reported_cost_usd=...)` records a provider-reported cost, kept apart from the
backend's estimate.

Durations use `time.perf_counter()` per span; a trace's duration is its own start-to-end
measurement, **not** the sum of its spans (spans may run in parallel).

## Usage

**Nested spans** nest automatically: a span's parent is the innermost open span of the same
trace. Siblings share a parent. Use `parent=` or `span.span(...)` to be explicit.

**Async** works the same way with `async with` (the objects are both sync and async context
managers). Parallel children created with `asyncio.gather` share the parent that was active when
they were started.

**Helpers without the `trace` object**: `watch.span("name")` attaches to the trace active in the
current context, and is a harmless no-op outside a trace. Decorators work on sync and async
functions:

```python
@watch.traced("support-agent", capture_input=True)  # new trace per call
async def handle(question): ...


@watch.spanned("search", kind="tool", capture_output=True)  # span in the active trace
def search(query): ...
```

Inputs/outputs of decorated functions are only recorded if you opt in. Generator functions are not
instrumented by the decorators (use `with watch.span(...)` inside them).

**Manual lifecycle**: `trace = watch.trace("x").start()` … `trace.end()` (idempotent). Spans left
open when their trace ends are closed automatically and flagged `auto_closed`.

**Errors**: an exception raised inside a `with` block is recorded on that span/trace (type,
message, stack trace) and **re-raised unchanged**. If you catch it inside the trace, the span is
marked failed but the trace stays successful. Record a handled error explicitly with
`span.record_exception(exc)`.

**Threads**: context does not flow into plain threads. Use `asyncio.to_thread`, or
`contextvars.copy_context().run(fn)`, to keep the parent trace.

**Current context**: `agentwatch.get_current_trace()` / `get_current_span()`.

## Configuration

Arguments of `AgentWatch(...)`; `api_key`, `endpoint`, `project`, `environment` fall back to
`AGENTWATCH_API_KEY`, `AGENTWATCH_ENDPOINT`, `AGENTWATCH_PROJECT`, `AGENTWATCH_ENVIRONMENT`.

| Argument | Default | Meaning |
|---|---|---|
| `api_key`, `endpoint` | required | Project key and backend base URL (`http(s)://host:port`). |
| `project`, `environment` | `None` | Optional labels sent with telemetry. |
| `metadata` | `{}` | Default metadata added to every trace. |
| `enabled` | `True` | `False` (or `AGENTWATCH_ENABLED=false`) makes everything a no-op. |
| `exporter` | `"http"` | `"console"` prints batches (no key/endpoint needed), or pass any object with `send(payload)` and `close()`. |
| `capture_io` | `True` | `False` never records inputs or outputs (privacy). |
| `sample_rate` | `1.0` | Fraction of traces recorded (a trace and its spans are kept or dropped together). |
| `timeout` | `5.0` s | Per-request timeout. |
| `max_retries` / `retry_backoff` / `max_retry_delay` | `3` / `0.5` s / `30` s | Retries for network errors, timeouts, 408/429/5xx; exponential backoff with jitter; `Retry-After` honoured. |
| `flush_interval` / `max_batch_size` | `2.0` s / `100` | How long an item may wait / how many items per request. |
| `max_queue_size` | `10000` | Buffer size; beyond it new items are dropped (and counted). |
| `max_payload_chars` | `10000` | Per input/output; longer values are truncated and flagged. |
| `shutdown_timeout` | `5.0` s | Max time spent flushing at exit. |
| `on_error` | `None` | Called (on the worker thread) when a batch is abandoned. |

Invalid configuration raises `AgentWatchConfigError` **at construction**, listing every problem.
That is the only exception the SDK ever raises.

## Redacting sensitive data

Pass a `str -> str` function to remove personal data or secrets before anything leaves your
process:

```python
import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.\w+")
watch = AgentWatch(..., redact=lambda text: EMAIL.sub("[email]", text))
```

- Applied to inputs, outputs, error messages and stack traces, metadata (keys and string values),
  and user/session ids.
- **Not** applied to trace, span, agent or model names, or to numbers in metadata: don't put
  sensitive data there.
- If the function raises or returns something other than a string, the value is sent as
  `[redaction failed]`, never unredacted.
- It runs on your thread when a trace or span ends, once per field, so keep it fast.
- To record no inputs or outputs at all, use `capture_io=False`.

## Delivery guarantees

- **Never breaks your app.** Every SDK code path is guarded; exceptions from your code pass
  through untouched, and nothing the SDK does can raise into it.
- **Non-blocking.** Finished spans go onto a bounded in-memory queue (O(1)); a background daemon
  thread batches and sends them. Network slowness never slows your code.
- **Retries** transient failures; **does not retry** `401/403` (bad/revoked key) or other `4xx`.
  Abandoned batches are logged once per 30 s and counted.
- **At-least-once**: a retried batch may be seen twice by the backend, which de-duplicates by ID.
- **Best effort, in memory**: if the process crashes, or the backend stays down longer than the
  retries/queue allow, telemetry is lost. Nothing is written to disk.
- `watch.flush()` / `await watch.aflush()` wait for delivery; `watch.shutdown()` (or using the
  client as a context manager, or normal interpreter exit via `atexit`) flushes for at most
  `shutdown_timeout` seconds.
- `watch.stats()` returns counters: `queued`, `sent_batches`, `sent_traces`, `sent_spans`,
  `retries`, `failed_batches`, `lost_items`, `dropped_items`, `pending`.
- Safe across `fork` (the child starts a fresh worker). The API key is never logged.

Wire format: [`docs/SDK_WIRE_FORMAT.md`](../docs/SDK_WIRE_FORMAT.md).
