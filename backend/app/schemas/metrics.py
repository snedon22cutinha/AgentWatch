"""Dashboard metric responses.

Conventions: token and cost fields are ``null`` when no span in the window reported them
(unavailable), never ``0``. Costs are decimal strings (exact). ``estimated_*`` comes from the
price table; ``reported_*`` is the provider's own figure -- they are never combined.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class Window(BaseModel):
    start: datetime
    end: datetime


class TokenTotals(BaseModel):
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None


class CostTotals(BaseModel):
    estimated_cost_usd: Decimal | None  # from the price table (an estimate)
    reported_cost_usd: Decimal | None  # reported by the provider (actual)
    estimated_spans: int  # spans that contributed to estimated_cost_usd
    no_pricing_spans: int  # usage known, but no price configured
    no_usage_spans: int  # provider reported no usable token usage
    reported_cost_spans: int


class LatencyStats(BaseModel):
    count: int
    avg_ms: float | None
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None


class KindLatency(LatencyStats):
    kind: str


class SummaryResponse(BaseModel):
    window: Window
    llm_spans: int
    spans_with_usage: int
    spans_without_usage: int
    tokens: TokenTotals
    cost: CostTotals
    trace_latency: LatencyStats


class LatencyResponse(BaseModel):
    window: Window
    traces: LatencyStats  # end-to-end trace duration (measured, not a sum of spans)
    spans_by_kind: list[KindLatency]  # e.g. tool, api, llm


class CostBreakdownRow(BaseModel):
    spans: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: Decimal | None
    reported_cost_usd: Decimal | None
    estimated_spans: int
    no_pricing_spans: int
    no_usage_spans: int


class ModelCostRow(CostBreakdownRow):
    provider: str | None
    model: str | None


class AgentCostRow(CostBreakdownRow):
    agent_id: uuid.UUID | None
    agent_name: str | None  # null = traces not linked to a registered agent
    traces: int


class ModelCostResponse(BaseModel):
    window: Window
    items: list[ModelCostRow]


class AgentCostResponse(BaseModel):
    window: Window
    items: list[AgentCostRow]


class SlowTrace(BaseModel):
    trace_id: uuid.UUID
    external_trace_id: str
    name: str
    agent_name: str | None
    status: str
    started_at: datetime
    duration_ms: float
    total_input_tokens: int | None
    total_output_tokens: int | None
    total_estimated_cost_usd: Decimal | None
    # The totals above only include LLM spans that reported usage / have a price. These say
    # how much is missing, so a partial total is never mistaken for the full cost.
    llm_spans: int
    llm_spans_without_usage: int
    llm_spans_without_price: int
    cost_complete: bool  # True only if every LLM span in the trace has an estimated cost


class SlowestResponse(BaseModel):
    window: Window
    items: list[SlowTrace]
