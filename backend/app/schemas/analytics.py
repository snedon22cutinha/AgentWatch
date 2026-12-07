"""Analytics responses. Numbers are SQL aggregates over stored telemetry.

``null`` always means "unknown / no data" (never a fabricated 0). Counts are real zeros.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.metrics import CostTotals, LatencyStats, TokenTotals, Window


class TraceCounts(BaseModel):
    total: int
    success: int
    error: int
    running: int  # started but not finished (or only seen through its spans)
    success_rate: float | None  # success / (success + error); null if none finished


class DimensionScore(BaseModel):
    dimension: str
    avg_score: float | None  # 0..1; null when nothing has been evaluated
    count: int


class AnalyticsSummary(BaseModel):
    window: Window
    traces: TraceCounts
    span_errors: int
    latency: LatencyStats  # trace durations as measured (not summed from spans)
    tokens: TokenTotals
    cost: CostTotals
    unknown_cost_spans: int  # LLM spans with no usage or no price (excluded from the cost total)
    quality: list[DimensionScore]  # always the four allowed dimensions


Metric = Literal["traces", "errors", "success_rate", "latency_p95", "tokens", "cost"]
Interval = Literal["hour", "day", "week"]


class SeriesPoint(BaseModel):
    bucket_start: datetime
    value: float | None


class TimeSeries(BaseModel):
    window: Window
    metric: Metric
    interval: Interval
    unit: str
    points: list[SeriesPoint]  # every bucket in the window, in order; gaps are 0 (counts) or null


class BreakdownRow(BaseModel):
    key: str | None
    provider: str | None = None  # by=model
    kind: str | None = None  # by=span_name / tool
    count: int
    error_count: int
    error_rate: float | None
    avg_ms: float | None
    p50_ms: float | None
    p95_ms: float | None
    max_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: float | None
    reported_cost_usd: float | None
    no_pricing_spans: int
    no_usage_spans: int


class Breakdown(BaseModel):
    window: Window
    by: Literal["model", "span_name", "tool", "status"]
    items: list[BreakdownRow]


class QualityPoint(BaseModel):
    bucket_start: datetime
    dimension: str
    avg_score: float
    count: int


class QualityByModel(BaseModel):
    provider: str | None
    model: str | None  # null = trace-level evaluations
    dimension: str
    avg_score: float
    count: int


class LowScore(BaseModel):
    """One completed evaluation at or below the requested score."""

    evaluation_id: uuid.UUID
    trace_id: uuid.UUID | None
    trace_name: str | None
    span_id: uuid.UUID | None  # null = trace-level evaluation
    span_name: str | None
    provider: str | None
    model: str | None
    dimension: str
    score: float
    rationale: str | None
    evaluator_version: str
    occurred_at: datetime  # start of the judged span (or trace)


class QualityResponse(BaseModel):
    window: Window
    interval: Interval
    overall: list[DimensionScore]
    timeseries: list[QualityPoint]  # only buckets that have evaluations
    by_model: list[QualityByModel]
