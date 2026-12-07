"""Traces and spans.

A :class:`Trace` is one end-to-end agent execution; a :class:`Span` is a unit of work inside it
(an LLM call, a tool call, an API request, ...). Both are context managers that work with
``with`` *and* ``async with``::

    with watch.trace("support-agent") as trace:
        with trace.span("search", kind="tool") as span:
            span.set_input("refund policy")

Design rules (see CLAUDE.md, rule 6): nothing in this module may raise into user code, and
``__exit__`` never swallows the user's exception -- it records it and lets it propagate.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, TypeVar, cast

from agentwatch import _utils, redaction
from agentwatch.context import (
    _current_span,
    _current_trace,
    get_current_span,
    restore_var,
    set_var,
)
from agentwatch.usage import Usage, count, extract_usage, normalize_cost

if TYPE_CHECKING:
    from agentwatch.client import AgentWatch

logger = logging.getLogger("agentwatch")

SpanKind = Literal["agent", "llm", "tool", "api", "chain", "other"]
VALID_KINDS = frozenset({"agent", "llm", "tool", "api", "chain", "other"})
Status = Literal["created", "running", "ok", "error"]

F = TypeVar("F", bound=Callable[..., Any])


def _safe(fn: F) -> F:
    """Make a mutator fail-safe: log and swallow any internal error, return ``self``."""

    @functools.wraps(fn)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(self, *args, **kwargs)
        except Exception:
            logger.debug("agentwatch: %s failed", fn.__name__, exc_info=True)
            return self

    return cast(F, wrapper)


class _Observation:
    """Behaviour shared by traces and spans."""

    def __init__(
        self,
        client: AgentWatch,
        name: str,
        *,
        input: Any = None,
        metadata: Mapping[str, Any] | None = None,
        recording: bool,
    ) -> None:
        self._client = client
        self.name = _utils.truncate(str(name) if name else "unnamed", 200)[0]
        self.recording = recording
        self.status: Status = "created"
        self.error: dict[str, Any] | None = None
        self.started_at: datetime | None = None
        self.ended_at: datetime | None = None
        self._duration_ms: float | None = None
        self._t0: float | None = None
        self._ended = False
        self._lock = threading.Lock()
        self._input: str | None = None
        self._output: str | None = None
        self._truncated: dict[str, bool] = {}
        self._metadata: dict[str, Any] = {}
        if input is not None:
            self.set_input(input)
        if metadata:
            self.update_metadata(metadata)

    # -- data capture --------------------------------------------------------------------

    @property
    def _headroom(self) -> int:
        """Extra characters captured when a redactor will trim the value later."""
        return redaction.HEADROOM if self._client._redact is not None else 0

    @_safe
    def set_input(self, value: Any) -> Any:
        """Record the input (prompt, request, arguments...). Large values are truncated."""
        if not self._client.config.capture_io:
            return self
        text, truncated = _utils.to_text(
            value, self._client.config.max_payload_chars + self._headroom
        )
        self._input = text
        self._truncated["input_truncated"] = truncated
        return self

    @_safe
    def set_output(self, value: Any) -> Any:
        """Record the output (response, result...). Large values are truncated."""
        if not self._client.config.capture_io:
            return self
        text, truncated = _utils.to_text(
            value, self._client.config.max_payload_chars + self._headroom
        )
        self._output = text
        self._truncated["output_truncated"] = truncated
        return self

    @_safe
    def set_metadata(self, key: str, value: Any) -> Any:
        """Attach one custom metadata entry (JSON-safe values are kept, others are stringified)."""
        if key not in self._metadata and len(self._metadata) >= _utils.MAX_METADATA_KEYS:
            logger.debug("agentwatch: metadata key limit reached, dropping %r", key)
            return self
        self._metadata[str(key)[:100]] = _utils.clean_metadata_value(
            value, redaction.METADATA_CHARS + self._headroom
        )
        return self

    @_safe
    def update_metadata(self, values: Mapping[str, Any]) -> Any:
        for k, v in values.items():
            self.set_metadata(k, v)
        return self

    @property
    def metadata(self) -> dict[str, Any]:
        return dict(self._metadata)

    @property
    def input(self) -> str | None:
        return self._input

    @property
    def output(self) -> str | None:
        return self._output

    @_safe
    def record_exception(self, exc: BaseException | str) -> Any:
        """Mark this trace/span as failed without raising (e.g. for a handled error)."""
        self.error = _utils.exception_info(exc, self._headroom)
        self.status = "error"
        return self

    set_error = record_exception

    # -- timing / lifecycle --------------------------------------------------------------

    @property
    def duration_ms(self) -> float | None:
        """Elapsed milliseconds (final once ended, running total before that)."""
        if self._duration_ms is not None:
            return self._duration_ms
        if self._t0 is not None:
            return (time.perf_counter() - self._t0) * 1000.0
        return None

    @property
    def is_ended(self) -> bool:
        return self._ended

    def start(self) -> Any:
        try:
            if self.status == "created":
                self.started_at = _utils.utcnow()
                self._t0 = time.perf_counter()
                self.status = "running"
                self._on_start()
        except Exception:
            logger.debug("agentwatch: start failed", exc_info=True)
        return self

    def end(self, exc: BaseException | None = None) -> None:
        """Finish. Safe to call more than once; later calls are ignored."""
        with self._lock:
            if self._ended:
                return
            self._ended = True
        try:
            if self.status == "created":
                self.started_at = _utils.utcnow()
                self._t0 = time.perf_counter()
            self._before_finish()
            if exc is not None and not isinstance(exc, GeneratorExit):
                self.record_exception(exc)
            assert self._t0 is not None and self.started_at is not None
            self._duration_ms = (time.perf_counter() - self._t0) * 1000.0
            # Derive the end time from the monotonic duration so end >= start always holds,
            # even if the wall clock is adjusted while running.
            self.ended_at = self.started_at + timedelta(milliseconds=self._duration_ms)
            if self.status != "error":
                self.status = "ok"
            self._export()
        except Exception:
            logger.debug("agentwatch: end failed", exc_info=True)
        finally:
            try:
                self._on_end()
            except Exception:
                logger.debug("agentwatch: cleanup failed", exc_info=True)

    # hooks for subclasses
    def _on_start(self) -> None: ...
    def _before_finish(self) -> None: ...
    def _on_end(self) -> None: ...
    def _export(self) -> None: ...

    def _attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = dict(self._metadata)
        attrs.update({k: True for k, v in self._truncated.items() if v})
        return attrs

    def _error_wire(self) -> dict[str, Any] | None:
        return self.error

    # -- context manager protocol --------------------------------------------------------

    def __enter__(self) -> Any:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        self.end(exc)
        return False  # never suppress the user's exception

    async def __aenter__(self) -> Any:
        return self.start()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        self.end(exc)
        return False


class Span(_Observation):
    """A unit of work inside a trace. Create with ``trace.span(...)`` or ``watch.span(...)``."""

    def __init__(
        self,
        client: AgentWatch,
        trace: Trace | None,
        name: str,
        *,
        kind: str = "other",
        parent: Span | None = None,
        input: Any = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        recording = trace is not None and trace.recording
        super().__init__(client, name, input=input, metadata=metadata, recording=recording)
        self.trace = trace
        self.parent = parent
        self.span_id = _utils.new_span_id()
        if kind not in VALID_KINDS:
            logger.warning("agentwatch: unknown span kind %r, using 'other'", kind)
            kind = "other"
        self.kind: str = kind
        self.provider: str | None = None
        self.model: str | None = None
        # Token usage: None means "not reported" (never 0 unless the provider said 0).
        self.input_tokens: int | None = None
        self.output_tokens: int | None = None
        self.total_tokens: int | None = None
        self.cached_input_tokens: int | None = None
        self.reasoning_tokens: int | None = None
        self.usage_source: str | None = None
        self.usage_details: dict[str, int] | None = None
        self.usage_raw: dict[str, Any] | None = None
        # Cost reported by the provider itself (actual); distinct from the backend's estimate.
        self.reported_cost_usd: str | None = None
        self._prev_span: Span | None = None

    @property
    def trace_id(self) -> str | None:
        return self.trace.trace_id if self.trace else None

    @property
    def parent_span_id(self) -> str | None:
        return self.parent.span_id if self.parent else None

    @_safe
    def set_llm(
        self,
        *,
        model: str | None = None,
        provider: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        cached_input_tokens: int | None = None,
        reasoning_tokens: int | None = None,
        reported_cost_usd: Any = None,
    ) -> Span:
        """Record model and token usage by hand. Arguments left as ``None`` are not touched.

        Use :meth:`record_usage` instead when you have the provider response: it reads the
        provider's own numbers. Values that are not non-negative integers are ignored (never
        clamped to 0). ``reported_cost_usd`` is a cost the provider itself reported; the
        backend's price-table estimate is stored separately.
        """
        if model is not None:
            self.model = str(model).strip().removeprefix("models/")[:160] or None
        if provider is not None:
            self.provider = str(provider).strip().lower()[:80] or None
        manual = False
        for attr, value in (
            ("input_tokens", input_tokens),
            ("output_tokens", output_tokens),
            ("total_tokens", total_tokens),
            ("cached_input_tokens", cached_input_tokens),
            ("reasoning_tokens", reasoning_tokens),
        ):
            if value is None:
                continue
            valid = count(value)
            if valid is None:
                logger.warning("agentwatch: ignoring invalid %s=%r", attr, value)
                continue
            setattr(self, attr, valid)
            manual = True
        if manual and self.usage_source is None:
            self.usage_source = "manual"
        if reported_cost_usd is not None:
            cost = normalize_cost(reported_cost_usd)
            if cost is None:
                logger.warning(
                    "agentwatch: ignoring invalid reported_cost_usd=%r", reported_cost_usd
                )
            else:
                self.reported_cost_usd = cost
        return self

    def record_usage(
        self, response: Any, *, provider: str | None = None, model: str | None = None
    ) -> Usage:
        """Record the token usage reported in an OpenAI or Gemini response.

        ``response`` may be the SDK response object, its dict/JSON form, or just the usage
        object. ``provider`` (``"openai"``/``"gemini"``) selects the format; when omitted it is
        detected from the response's shape. Returns the extracted :class:`Usage`; if the
        provider reported nothing, ``usage.available`` is False and no token field is set (they
        stay ``None`` -- unavailable -- not 0).
        """
        try:
            usage = extract_usage(response, provider)
            self.input_tokens = usage.input_tokens
            self.output_tokens = usage.output_tokens
            self.total_tokens = usage.total_tokens
            self.cached_input_tokens = usage.cached_input_tokens
            self.reasoning_tokens = usage.reasoning_tokens
            self.usage_details = dict(usage.details) or None
            self.usage_raw = usage.raw
            self.usage_source = usage.source if usage.available else None
            if self.provider is None and usage.source is not None:
                self.provider = usage.source
            if model is not None:
                self.model = str(model).strip().removeprefix("models/")[:160] or None
            elif self.model is None and usage.model:
                self.model = usage.model
            return usage
        except Exception:
            logger.debug("agentwatch: record_usage failed", exc_info=True)
            return Usage()

    def span(self, name: str, **kwargs: Any) -> Span:
        """Create a child span of this span."""
        kwargs["parent"] = self
        if self.trace is None:
            return Span(self._client, None, name, **kwargs)
        return self.trace.span(name, **kwargs)

    def _on_start(self) -> None:
        self._prev_span = set_var(_current_span, self)
        if self.trace is not None:
            self.trace._register(self)

    def _on_end(self) -> None:
        # Restore the nearest enclosing span that is still open (out-of-order ends are legal).
        prev = self._prev_span
        while prev is not None and prev.is_ended:
            prev = prev._prev_span
        restore_var(_current_span, self, prev)
        if self.trace is not None:
            self.trace._unregister(self)

    def _auto_close(self) -> None:
        self.set_metadata("auto_closed", True)
        self.end()

    def _export(self) -> None:
        if self.recording:
            self._client._record_span(self)

    def to_wire(self) -> dict[str, Any]:
        assert self.started_at and self.ended_at
        return {
            "span_id": self.span_id,
            "trace_id": self.trace_id,
            "parent_span_id": self.parent_span_id,
            "name": self.name,
            "kind": self.kind,
            "status": self.status,
            "started_at": _utils.isoformat(self.started_at),
            "ended_at": _utils.isoformat(self.ended_at),
            "duration_ms": self._duration_ms,
            "provider": self.provider,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "usage_source": self.usage_source,
            "usage_details": self.usage_details,
            "usage_raw": self.usage_raw,
            "reported_cost_usd": self.reported_cost_usd,
            "input": self._input,
            "output": self._output,
            "attributes": self._attributes(),
            "error": self.error,
        }


class Trace(_Observation):
    """One end-to-end agent execution. Create with ``watch.trace(...)``."""

    def __init__(
        self,
        client: AgentWatch,
        name: str,
        *,
        agent_name: str | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        input: Any = None,
        metadata: Mapping[str, Any] | None = None,
        recording: bool = True,
    ) -> None:
        super().__init__(client, name, input=input, metadata=metadata, recording=recording)
        self.trace_id = _utils.new_trace_id()
        self.agent_name = _utils.truncate(str(agent_name or self.name), 200)[0]
        limit = redaction.ID_CHARS + self._headroom
        self.user_id = _utils.truncate(str(user_id), limit)[0] if user_id is not None else None
        self.session_id = (
            _utils.truncate(str(session_id), limit)[0] if session_id is not None else None
        )
        self._open_spans: list[Span] = []
        self._prev_trace: Trace | None = None

    def span(
        self,
        name: str,
        *,
        kind: str = "other",
        input: Any = None,
        metadata: Mapping[str, Any] | None = None,
        parent: Span | None = None,
    ) -> Span:
        """Create a span in this trace.

        Its parent is ``parent`` if given, otherwise the innermost span of this trace that is
        active in the current context (so spans nest automatically), otherwise it is a root span.
        """
        try:
            if parent is None:
                parent = self._live_current_span()
            return Span(
                self._client, self, name, kind=kind, parent=parent, input=input, metadata=metadata
            )
        except Exception:
            logger.debug("agentwatch: span creation failed", exc_info=True)
            return Span(self._client, None, name)

    def _live_current_span(self) -> Span | None:
        span = get_current_span()
        while span is not None and (span.trace is not self or span.is_ended):
            if span.trace is not self:
                return None
            span = span.parent
        return span

    def _register(self, span: Span) -> None:
        with self._lock:
            self._open_spans.append(span)

    def _unregister(self, span: Span) -> None:
        with self._lock:
            if span in self._open_spans:
                self._open_spans.remove(span)

    def _on_start(self) -> None:
        self._prev_trace = set_var(_current_trace, self)

    def _before_finish(self) -> None:
        with self._lock:
            leftover = list(self._open_spans)
        for span in reversed(leftover):  # close innermost first
            span._auto_close()

    def _on_end(self) -> None:
        prev = self._prev_trace
        while prev is not None and prev.is_ended:
            prev = prev._prev_trace
        restore_var(_current_trace, self, prev)

    def _export(self) -> None:
        if self.recording:
            self._client._record_trace(self)

    def to_wire(self) -> dict[str, Any]:
        assert self.started_at and self.ended_at
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "agent_name": self.agent_name,
            "status": "error" if self.status == "error" else "success",
            "started_at": _utils.isoformat(self.started_at),
            "ended_at": _utils.isoformat(self.ended_at),
            "duration_ms": self._duration_ms,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "input": self._input,
            "output": self._output,
            "attributes": {**dict(self._client.config.metadata), **self._attributes()},
            "error": self.error,
        }
