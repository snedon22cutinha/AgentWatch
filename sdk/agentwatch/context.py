"""Current trace/span tracking via ``contextvars``.

Works across ``await`` and asyncio tasks (each task copies the context when created). Plain
threads do NOT inherit the context automatically -- run thread work through
``contextvars.copy_context().run(...)`` (or ``asyncio.to_thread``) to keep the parent.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from agentwatch.trace import Span, Trace

_current_span: ContextVar[Span | None] = ContextVar("agentwatch_current_span", default=None)
_current_trace: ContextVar[Trace | None] = ContextVar("agentwatch_current_trace", default=None)

T = TypeVar("T")


def get_current_span() -> Span | None:
    """The innermost active span in this context, if any."""
    return _current_span.get()


def get_current_trace() -> Trace | None:
    """The active trace in this context, if any."""
    return _current_trace.get()


def set_var(var: ContextVar[Any], value: Any) -> Any:
    """Set a context var and return the previous value (for :func:`restore_var`)."""
    previous = var.get()
    var.set(value)
    return previous


def restore_var(var: ContextVar[Any], expected: Any, previous: Any) -> None:
    """Undo :func:`set_var`, but only if we are still the active value.

    If another span has already replaced us (out-of-order ``end()``), leave it alone.
    """
    if var.get() is expected:
        var.set(previous)
