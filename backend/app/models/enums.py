from __future__ import annotations

from enum import StrEnum


class TraceStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"


class SpanKind(StrEnum):
    AGENT = "agent"
    LLM = "llm"
    TOOL = "tool"
    API = "api"
    CHAIN = "chain"
    OTHER = "other"


class SpanStatus(StrEnum):
    OK = "ok"
    ERROR = "error"


class EventLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class EvaluationDimension(StrEnum):
    """The ONLY allowed quality dimensions (see CLAUDE.md rule 3)."""

    RELEVANCE = "relevance"
    CLARITY = "clarity"
    COMPLETENESS = "completeness"
    INSTRUCTION_FOLLOWING = "instruction_following"


class EvaluationStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class CostStatus(StrEnum):
    """Why a span has (or lacks) an estimated cost. NULL on non-LLM / not-yet-evaluated spans."""

    ESTIMATED = "estimated"  # computed from reported tokens and a price-table entry
    NO_USAGE = "no_usage"  # the provider reported no (or incomplete) token usage
    NO_PRICING = "no_pricing"  # usage is known but no price is configured for provider+model


class EvaluationRunStatus(StrEnum):
    """Lifecycle of one judge run for one span (see ``models.telemetry.EvaluationRun``)."""

    PENDING = "pending"  # queued; no judge call in flight
    RUNNING = "running"  # claimed by a worker (lease held), a judge call may be in flight
    COMPLETED = "completed"  # scores stored; never called again
    FAILED = "failed"  # gave up (attempt cap reached or non-retryable error)
