"""Response models for the read/query APIs (traces, spans, errors)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class CursorPage(BaseModel, Generic[T]):
    """Keyset-paginated page: pass ``next_cursor`` back as ``cursor`` for the next page."""

    items: list[T]
    next_cursor: str | None
    limit: int
    total: int | None = None  # only when include_total=true (it costs an extra COUNT)


class AgentRef(BaseModel):
    id: uuid.UUID
    name: str


class CostCoverage(BaseModel):
    """How complete the trace's token/cost totals are (they only cover LLM spans that
    reported usage / have a price; the rest are unknown, not zero)."""

    llm_spans: int
    llm_spans_without_usage: int
    llm_spans_without_price: int
    cost_complete: bool


class TraceListItem(CostCoverage):
    id: uuid.UUID
    external_trace_id: str
    name: str
    agent: AgentRef | None
    status: str
    started_at: datetime
    ended_at: datetime | None
    duration_ms: float | None
    total_input_tokens: int | None
    total_output_tokens: int | None
    total_estimated_cost_usd: Decimal | None
    error_count: int
    span_count: int
    models: list[str]
    user_identifier: str | None
    session_identifier: str | None
    attributes: dict[str, Any]


class ErrorInfo(BaseModel):
    error_type: str
    message: str | None
    stack_trace: str | None
    occurred_at: datetime


class EvaluationOut(BaseModel):
    id: uuid.UUID
    span_id: uuid.UUID | None
    dimension: str
    score: float | None
    rationale: str | None
    evaluator: str
    evaluator_version: str
    status: str
    error: str | None


class SpanDetail(BaseModel):
    id: uuid.UUID
    external_span_id: str
    parent_span_id: uuid.UUID | None
    external_parent_span_id: str | None
    depth: int
    offset_ms: float  # start relative to the trace start (for waterfall views)
    name: str
    kind: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    duration_ms: float | None
    provider: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None
    usage_source: str | None
    usage_details: dict[str, Any] | None
    reported_cost_usd: Decimal | None  # provider-reported (actual)
    estimated_cost_usd: Decimal | None  # price table x tokens (estimate)
    cost_status: str | None
    cost_details: dict[str, Any] | None
    pricing_version: int | None
    input: str | None
    output: str | None
    attributes: dict[str, Any]
    error: ErrorInfo | None
    evaluations: list[EvaluationOut]


class TraceDetail(TraceListItem):
    input: str | None
    output: str | None
    error: ErrorInfo | None  # trace-level error, if any
    # Spans in tree pre-order (parents before children, siblings by start time); `depth` and
    # `parent_span_id` let clients rebuild the tree. Spans with a missing parent are roots.
    spans: list[SpanDetail]
    spans_truncated: bool
    evaluations: list[EvaluationOut]  # trace-level evaluations (span_id is null)


class SpanListItem(BaseModel):
    id: uuid.UUID
    trace_id: uuid.UUID
    external_span_id: str
    name: str
    kind: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    duration_ms: float | None
    provider: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None
    reported_cost_usd: Decimal | None
    estimated_cost_usd: Decimal | None
    cost_status: str | None
    error_type: str | None


class ErrorGroup(BaseModel):
    fingerprint: str
    error_type: str
    sample_message: str | None  # from the most recent occurrence
    count: int
    affected_traces: int
    first_seen: datetime
    last_seen: datetime
    sample_trace_ids: list[uuid.UUID]  # most recent first


class ErrorOccurrence(BaseModel):
    id: uuid.UUID
    trace_id: uuid.UUID | None
    span_id: uuid.UUID | None
    span_name: str | None
    span_kind: str | None
    error_type: str
    message: str | None
    stack_trace: str | None
    occurred_at: datetime
