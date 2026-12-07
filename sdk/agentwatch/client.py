"""The :class:`AgentWatch` client: the single entry point of the SDK."""

from __future__ import annotations

import asyncio
import atexit
import functools
import inspect
import logging
import random
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any, TypeVar, overload

from agentwatch import redaction
from agentwatch.config import AgentWatchConfig, build_config
from agentwatch.context import get_current_span, get_current_trace
from agentwatch.errors import AgentWatchConfigError
from agentwatch.exporters import BatchExporter, ConsoleTransport, HttpTransport, Transport
from agentwatch.redaction import Redactor
from agentwatch.trace import Span, Trace

logger = logging.getLogger("agentwatch")

F = TypeVar("F", bound=Callable[..., Any])


class AgentWatch:
    """Client used to create traces and send telemetry to the AgentWatch backend.

    >>> watch = AgentWatch(api_key="aw_...", endpoint="http://localhost:8000")
    >>> with watch.trace("support-agent") as trace:
    ...     with trace.span("search", kind="tool"):
    ...         ...

    Invalid settings raise :class:`~agentwatch.errors.AgentWatchConfigError` at construction.
    After that the client never raises into your application: telemetry is queued in memory and
    delivered by a background thread, with timeouts and retries; failures are logged and counted
    (see :meth:`stats`).

    Args:
        api_key: Project API key (or ``AGENTWATCH_API_KEY``).
        endpoint: Backend base URL, e.g. ``http://localhost:8000`` (or ``AGENTWATCH_ENDPOINT``).
        project: Optional project label sent along with the telemetry.
        environment: Optional environment label such as ``"production"``.
        metadata: Default metadata attached to every trace.
        enabled: Set False to turn the SDK into a no-op (or ``AGENTWATCH_ENABLED=false``).
        exporter: ``"http"`` (default), ``"console"`` (print batches, for debugging), or any
            object with ``send(payload)`` / ``close()`` methods.
        capture_io: Set False to never record inputs/outputs (privacy).
        sample_rate: Fraction of traces to record, 0.0-1.0.
        timeout: Per-request timeout in seconds.
        max_retries: Retries for transient delivery failures (network, 5xx, 429).
        retry_backoff: Base delay in seconds for exponential backoff.
        flush_interval: Max seconds an item waits in the queue before being sent.
        max_batch_size: Max items per request.
        max_queue_size: Max buffered items; new items are dropped beyond this.
        max_payload_chars: Max characters kept per input/output.
        on_error: Optional callback invoked (on the worker thread) when a batch is abandoned.
        redact: Optional ``str -> str`` function to remove sensitive data. Applied to inputs,
            outputs, error messages and stack traces, metadata, and user/session ids before
            anything is queued. If it fails the value is replaced, never sent as-is.
    """

    def __init__(
        self,
        api_key: str | None = None,
        endpoint: str | None = None,
        *,
        project: str | None = None,
        environment: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        enabled: bool | None = None,
        exporter: str | Transport = "http",
        capture_io: bool = True,
        sample_rate: float = 1.0,
        timeout: float = 5.0,
        max_retries: int = 3,
        retry_backoff: float = 0.5,
        max_retry_delay: float = 30.0,
        flush_interval: float = 2.0,
        max_batch_size: int = 100,
        max_queue_size: int = 10_000,
        shutdown_timeout: float = 5.0,
        max_payload_chars: int = 10_000,
        on_error: Callable[[Exception], None] | None = None,
        redact: Redactor | None = None,
    ) -> None:
        if redact is not None and not callable(redact):
            raise AgentWatchConfigError(
                "Invalid AgentWatch configuration: redact must be a function taking a string"
            )
        self._redact = redact
        if isinstance(exporter, str) and exporter not in ("http", "console"):
            raise AgentWatchConfigError(
                f"Invalid AgentWatch configuration: exporter must be 'http', 'console' or a "
                f"transport object, got {exporter!r}"
            )
        if not isinstance(exporter, str) and not callable(getattr(exporter, "send", None)):
            raise AgentWatchConfigError(
                "Invalid AgentWatch configuration: a custom exporter needs a send(payload) method"
            )
        self.config: AgentWatchConfig = build_config(
            api_key=api_key,
            endpoint=endpoint,
            project=project,
            environment=environment,
            metadata=metadata,
            enabled=enabled,
            capture_io=capture_io,
            sample_rate=sample_rate,
            timeout=timeout,
            max_retries=max_retries,
            retry_backoff=retry_backoff,
            max_retry_delay=max_retry_delay,
            flush_interval=flush_interval,
            max_batch_size=max_batch_size,
            max_queue_size=max_queue_size,
            shutdown_timeout=shutdown_timeout,
            max_payload_chars=max_payload_chars,
            needs_http=exporter == "http",
        )
        self._exporter: BatchExporter | None = None
        self._shut_down = False
        if self.config.enabled:
            transport: Transport
            if exporter == "http":
                transport = HttpTransport(self.config)
            elif exporter == "console":
                transport = ConsoleTransport()
            else:
                transport = exporter  # type: ignore[assignment]
            self._exporter = BatchExporter(transport, self.config, on_error=on_error)
            atexit.register(self._atexit)

    # -- tracing API ---------------------------------------------------------------------

    def trace(
        self,
        name: str,
        *,
        agent_name: str | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        input: Any = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> Trace:
        """Create a trace (use as ``with``/``async with``, or call ``start()``/``end()``)."""
        try:
            return Trace(
                self,
                name,
                agent_name=agent_name,
                user_id=user_id,
                session_id=session_id,
                input=input,
                metadata=metadata,
                recording=self._should_record(),
            )
        except Exception:  # pragma: no cover - defensive
            logger.debug("agentwatch: trace creation failed", exc_info=True)
            return Trace(self, "unnamed", recording=False)

    def span(
        self,
        name: str,
        *,
        kind: str = "other",
        input: Any = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> Span:
        """Create a span in the trace that is active in the current context.

        Handy in helper functions that don't have the ``trace`` object. If no trace is active
        the span is a harmless no-op, so instrumented code also runs fine outside a trace.
        """
        trace = get_current_trace()
        if trace is None or trace.is_ended:
            return Span(self, None, name, kind=kind, input=input, metadata=metadata)
        return trace.span(name, kind=kind, input=input, metadata=metadata)

    def current_trace(self) -> Trace | None:
        return get_current_trace()

    def current_span(self) -> Span | None:
        return get_current_span()

    # -- decorators ----------------------------------------------------------------------

    @overload
    def traced(self, name: F) -> F: ...
    @overload
    def traced(
        self,
        name: str | None = None,
        *,
        agent_name: str | None = None,
        capture_input: bool = False,
        capture_output: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> Callable[[F], F]: ...

    def traced(
        self,
        name: Any = None,
        *,
        agent_name: str | None = None,
        capture_input: bool = False,
        capture_output: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> Any:
        """Decorator: run the (sync or async) function inside a new trace.

        Use bare (``@watch.traced``) or with options (``@watch.traced("name")``). Arguments and
        return values are only recorded when ``capture_input`` / ``capture_output`` are True.
        """

        def decorate(fn: F, trace_name: str) -> F:
            return self._wrap(
                fn,
                lambda: self.trace(trace_name, agent_name=agent_name, metadata=metadata),
                capture_input,
                capture_output,
            )

        if callable(name):
            return decorate(name, getattr(name, "__name__", "function"))
        return lambda fn: decorate(fn, name or getattr(fn, "__name__", "function"))

    @overload
    def spanned(self, name: F) -> F: ...
    @overload
    def spanned(
        self,
        name: str | None = None,
        *,
        kind: str = "other",
        capture_input: bool = False,
        capture_output: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> Callable[[F], F]: ...

    def spanned(
        self,
        name: Any = None,
        *,
        kind: str = "other",
        capture_input: bool = False,
        capture_output: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> Any:
        """Decorator: run the (sync or async) function inside a span of the active trace."""

        def decorate(fn: F, span_name: str) -> F:
            return self._wrap(
                fn,
                lambda: self.span(span_name, kind=kind, metadata=metadata),
                capture_input,
                capture_output,
            )

        if callable(name):
            return decorate(name, getattr(name, "__name__", "function"))
        return lambda fn: decorate(fn, name or getattr(fn, "__name__", "function"))

    @staticmethod
    def _wrap(
        fn: F,
        make: Callable[[], Trace | Span],
        capture_input: bool,
        capture_output: bool,
    ) -> F:
        if inspect.isgeneratorfunction(fn) or inspect.isasyncgenfunction(fn):
            logger.warning(
                "agentwatch: %s is a generator; decorators only time its creation, so it is "
                "left uninstrumented. Use `with watch.span(...)` inside it instead.",
                getattr(fn, "__name__", fn),
            )
            return fn

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                async with make() as obs:
                    if capture_input:
                        obs.set_input({"args": args, "kwargs": kwargs})
                    result = await fn(*args, **kwargs)
                    if capture_output:
                        obs.set_output(result)
                    return result

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            with make() as obs:
                if capture_input:
                    obs.set_input({"args": args, "kwargs": kwargs})
                result = fn(*args, **kwargs)
                if capture_output:
                    obs.set_output(result)
                return result

        return wrapper  # type: ignore[return-value]

    # -- delivery ------------------------------------------------------------------------

    def flush(self, timeout: float | None = 10.0) -> bool:
        """Block until queued telemetry is delivered (or given up on). False on timeout."""
        if self._exporter is None:
            return True
        try:
            return self._exporter.flush(timeout)
        except Exception:
            logger.debug("agentwatch: flush failed", exc_info=True)
            return False

    async def aflush(self, timeout: float | None = 10.0) -> bool:
        """Async-friendly :meth:`flush` (runs in a worker thread, doesn't block the loop)."""
        return await asyncio.to_thread(self.flush, timeout)

    def shutdown(self, timeout: float | None = None) -> bool:
        """Flush remaining telemetry and stop the background thread. Idempotent."""
        if self._exporter is None or self._shut_down:
            return True
        self._shut_down = True
        try:
            atexit.unregister(self._atexit)
        except Exception:  # pragma: no cover
            pass
        try:
            return self._exporter.shutdown(
                self.config.shutdown_timeout if timeout is None else timeout
            )
        except Exception:
            logger.debug("agentwatch: shutdown failed", exc_info=True)
            return False

    close = shutdown

    def stats(self) -> dict[str, int]:
        """Delivery counters: queued, sent_*, retries, failed_batches, lost_items, pending..."""
        return self._exporter.stats() if self._exporter is not None else {}

    @property
    def enabled(self) -> bool:
        return self.config.enabled and not self._shut_down

    def __enter__(self) -> AgentWatch:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.shutdown()

    def __repr__(self) -> str:
        return f"AgentWatch(endpoint={self.config.endpoint!r}, enabled={self.enabled})"

    # -- internals -----------------------------------------------------------------------

    def _atexit(self) -> None:
        self.shutdown()

    def _should_record(self) -> bool:
        if self._exporter is None or self._shut_down:
            return False
        rate = self.config.sample_rate
        return rate >= 1.0 or random.random() < rate

    def _record_span(self, span: Span) -> None:
        if self._exporter is not None:
            self._submit("span", span.to_wire())

    def _record_trace(self, trace: Trace) -> None:
        if self._exporter is not None:
            self._submit("trace", trace.to_wire())

    def _submit(self, kind: str, item: dict[str, Any]) -> None:
        # A failure here propagates to end(), which logs it: the item is dropped, not sent raw.
        if self._redact is not None:
            item = redaction.redact_item(item, self._redact, self.config.max_payload_chars)
        assert self._exporter is not None
        self._exporter.submit(kind, item)
