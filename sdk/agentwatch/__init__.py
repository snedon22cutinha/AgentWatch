"""AgentWatch Python SDK: observability for AI agents.

from agentwatch import AgentWatch

watch = AgentWatch(api_key="...", endpoint="http://localhost:8000")
with watch.trace("support-agent") as trace:
    with trace.span("llm-response", kind="llm") as span:
        ...
"""

import logging as _logging

from agentwatch._version import __version__
from agentwatch.client import AgentWatch
from agentwatch.config import AgentWatchConfig
from agentwatch.context import get_current_span, get_current_trace
from agentwatch.errors import AgentWatchConfigError, AgentWatchError, DeliveryError
from agentwatch.trace import Span, Trace

_logging.getLogger("agentwatch").addHandler(_logging.NullHandler())

__all__ = [
    "AgentWatch",
    "AgentWatchConfig",
    "AgentWatchConfigError",
    "AgentWatchError",
    "DeliveryError",
    "Span",
    "Trace",
    "__version__",
    "get_current_span",
    "get_current_trace",
]
