"""Dashboard metrics: SQL aggregates over stored telemetry. Nothing is cached or invented."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import BigInteger, Select, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError
from app.models import Agent, CostStatus, Span, Trace
from app.schemas.metrics import (
    AgentCostResponse,
    AgentCostRow,
    CostTotals,
    KindLatency,
    LatencyResponse,
    LatencyStats,
    ModelCostResponse,
    ModelCostRow,
    SlowestResponse,
    SlowTrace,
    SummaryResponse,
    TokenTotals,
    Window,
)
from app.services.projects import get_readable_project

DEFAULT_WINDOW = timedelta(days=7)
MAX_WINDOW = timedelta(days=366)


def resolve_window(start: datetime | None, end: datetime | None) -> Window:
    end = end or datetime.now(UTC)
    start = start or end - DEFAULT_WINDOW
    if start.tzinfo is None or end.tzinfo is None:
        raise BadRequestError("`from` and `to` must include a timezone, e.g. 2026-01-01T00:00:00Z")
    if start >= end:
        raise BadRequestError("`from` must be earlier than `to`")
    if end - start > MAX_WINDOW:
        raise BadRequestError("The time window may not exceed 366 days")
    return Window(start=start, end=end)


# -- shared expressions ---------------------------------------------------------------------

_has_usage = or_(
    Span.input_tokens.is_not(None), Span.output_tokens.is_not(None), Span.total_tokens.is_not(None)
)
_is_llm = or_(Span.kind == "llm", Span.model.is_not(None), _has_usage)
# per-span total: the provider's own total if given, else input + output when both are known
# Widened before adding: two large int4 counts would overflow inside PostgreSQL.
_span_total = func.coalesce(
    Span.total_tokens, cast(Span.input_tokens, BigInteger) + Span.output_tokens
)


def _span_filter(project_id: uuid.UUID, w: Window) -> tuple[Any, ...]:
    return (Span.project_id == project_id, Span.started_at >= w.start, Span.started_at < w.end)


def _count_where(condition: Any) -> Any:
    return func.count().filter(condition)


def _cost_columns() -> list[Any]:
    return [
        func.count().label("spans"),
        func.sum(Span.input_tokens).label("input_tokens"),
        func.sum(Span.output_tokens).label("output_tokens"),
        func.sum(_span_total).label("total_tokens"),
        func.sum(Span.estimated_cost_usd).label("estimated_cost_usd"),
        func.sum(Span.reported_cost_usd).label("reported_cost_usd"),
        _count_where(Span.cost_status == CostStatus.ESTIMATED).label("estimated_spans"),
        _count_where(Span.cost_status == CostStatus.NO_PRICING).label("no_pricing_spans"),
        _count_where(Span.cost_status == CostStatus.NO_USAGE).label("no_usage_spans"),
    ]


def _latency_columns(col: Any) -> list[Any]:
    return [
        func.count(col).label("count"),
        func.avg(col).label("avg_ms"),
        func.percentile_cont(0.5).within_group(col).label("p50_ms"),
        func.percentile_cont(0.95).within_group(col).label("p95_ms"),
        func.percentile_cont(0.99).within_group(col).label("p99_ms"),
        func.max(col).label("max_ms"),
    ]


def _latency(row: Any) -> LatencyStats:
    return LatencyStats(
        count=row.count or 0,
        avg_ms=_f(row.avg_ms),
        p50_ms=_f(row.p50_ms),
        p95_ms=_f(row.p95_ms),
        p99_ms=_f(row.p99_ms),
        max_ms=_f(row.max_ms),
    )


def _f(value: Any) -> float | None:
    return None if value is None else float(value)


def _trace_filter(project_id: uuid.UUID, w: Window) -> tuple[Any, ...]:
    return (
        Trace.project_id == project_id,
        Trace.started_at >= w.start,
        Trace.started_at < w.end,
        Trace.duration_ms.is_not(None),
    )


# -- endpoints' logic -----------------------------------------------------------------------


async def summary(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, w: Window
) -> SummaryResponse:
    await get_readable_project(session, owner_id, project_id)
    spans = (
        await session.execute(
            select(
                _count_where(_is_llm).label("llm_spans"),
                _count_where(and_(_is_llm, _has_usage)).label("with_usage"),
                _count_where(and_(_is_llm, ~_has_usage)).label("without_usage"),
                func.sum(Span.input_tokens).label("input_tokens"),
                func.sum(Span.output_tokens).label("output_tokens"),
                func.sum(_span_total).label("total_tokens"),
                func.sum(Span.cached_input_tokens).label("cached"),
                func.sum(Span.reasoning_tokens).label("reasoning"),
                func.sum(Span.estimated_cost_usd).label("estimated"),
                func.sum(Span.reported_cost_usd).label("reported"),
                _count_where(Span.cost_status == CostStatus.ESTIMATED).label("estimated_spans"),
                _count_where(Span.cost_status == CostStatus.NO_PRICING).label("no_pricing"),
                _count_where(Span.cost_status == CostStatus.NO_USAGE).label("no_usage"),
                _count_where(Span.reported_cost_usd.is_not(None)).label("reported_spans"),
            ).where(*_span_filter(project_id, w))
        )
    ).one()
    traces = (
        await session.execute(
            select(*_latency_columns(Trace.duration_ms)).where(*_trace_filter(project_id, w))
        )
    ).one()
    return SummaryResponse(
        window=w,
        llm_spans=spans.llm_spans or 0,
        spans_with_usage=spans.with_usage or 0,
        spans_without_usage=spans.without_usage or 0,
        tokens=TokenTotals(
            input_tokens=spans.input_tokens,
            output_tokens=spans.output_tokens,
            total_tokens=spans.total_tokens,
            cached_input_tokens=spans.cached,
            reasoning_tokens=spans.reasoning,
        ),
        cost=CostTotals(
            estimated_cost_usd=spans.estimated,
            reported_cost_usd=spans.reported,
            estimated_spans=spans.estimated_spans or 0,
            no_pricing_spans=spans.no_pricing or 0,
            no_usage_spans=spans.no_usage or 0,
            reported_cost_spans=spans.reported_spans or 0,
        ),
        trace_latency=_latency(traces),
    )


async def latency(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, w: Window
) -> LatencyResponse:
    await get_readable_project(session, owner_id, project_id)
    traces = (
        await session.execute(
            select(*_latency_columns(Trace.duration_ms)).where(*_trace_filter(project_id, w))
        )
    ).one()
    by_kind = await session.execute(
        select(Span.kind.label("kind"), *_latency_columns(Span.duration_ms))
        .where(*_span_filter(project_id, w), Span.duration_ms.is_not(None))
        .group_by(Span.kind)
        .order_by(Span.kind)
    )
    return LatencyResponse(
        window=w,
        traces=_latency(traces),
        spans_by_kind=[KindLatency(kind=r.kind.value, **_latency(r).model_dump()) for r in by_kind],
    )


async def cost_by_model(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, w: Window, limit: int
) -> ModelCostResponse:
    await get_readable_project(session, owner_id, project_id)
    query: Select[Any] = (
        select(Span.provider, Span.model, *_cost_columns())
        .where(*_span_filter(project_id, w), _is_llm)
        .group_by(Span.provider, Span.model)
        .order_by(
            func.sum(Span.estimated_cost_usd).desc().nulls_last(),
            func.count().desc(),
            Span.provider,
            Span.model,
        )
        .limit(limit)
    )
    rows = (await session.execute(query)).all()
    return ModelCostResponse(
        window=w, items=[ModelCostRow.model_validate(r, from_attributes=True) for r in rows]
    )


async def cost_by_agent(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, w: Window, limit: int
) -> AgentCostResponse:
    await get_readable_project(session, owner_id, project_id)
    query: Select[Any] = (
        select(
            Agent.id.label("agent_id"),
            Agent.name.label("agent_name"),
            func.count(func.distinct(Span.trace_id)).label("traces"),
            *_cost_columns(),
        )
        .select_from(Span)
        .join(Trace, Trace.id == Span.trace_id)
        .outerjoin(Agent, Agent.id == Trace.agent_id)
        .where(*_span_filter(project_id, w), _is_llm)
        .group_by(Agent.id, Agent.name)
        .order_by(
            func.sum(Span.estimated_cost_usd).desc().nulls_last(),
            func.count().desc(),
            Agent.name,
        )
        .limit(limit)
    )
    rows = (await session.execute(query)).all()
    return AgentCostResponse(
        window=w, items=[AgentCostRow.model_validate(r, from_attributes=True) for r in rows]
    )


async def slowest_traces(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, w: Window, limit: int
) -> SlowestResponse:
    await get_readable_project(session, owner_id, project_id)
    rows = (
        await session.execute(
            select(Trace, Agent.name.label("agent_name"))
            .outerjoin(Agent, Agent.id == Trace.agent_id)
            .where(*_trace_filter(project_id, w))
            .order_by(Trace.duration_ms.desc(), Trace.id)
            .limit(limit)
        )
    ).all()
    ids = [t.id for t, _ in rows]
    coverage: dict[uuid.UUID, Any] = {}
    if ids:
        cov = await session.execute(
            select(
                Span.trace_id,
                func.count().label("llm"),
                _count_where(Span.cost_status == CostStatus.NO_USAGE).label("no_usage"),
                _count_where(Span.cost_status == CostStatus.NO_PRICING).label("no_price"),
                _count_where(Span.cost_status == CostStatus.ESTIMATED).label("estimated"),
            )
            .where(Span.trace_id.in_(ids), _is_llm)
            .group_by(Span.trace_id)
        )
        coverage = {r.trace_id: r for r in cov}

    def _cov(trace_id: uuid.UUID) -> dict[str, Any]:
        c = coverage.get(trace_id)
        llm = c.llm if c else 0
        return {
            "llm_spans": llm,
            "llm_spans_without_usage": c.no_usage if c else 0,
            "llm_spans_without_price": c.no_price if c else 0,
            "cost_complete": c is not None and c.estimated == llm,
        }

    return SlowestResponse(
        window=w,
        items=[
            SlowTrace(
                trace_id=t.id,
                external_trace_id=t.external_trace_id,
                name=t.name,
                agent_name=agent_name,
                status=t.status.value,
                started_at=t.started_at,
                duration_ms=float(t.duration_ms or 0.0),  # query filters out NULL
                total_input_tokens=t.total_input_tokens,
                total_output_tokens=t.total_output_tokens,
                total_estimated_cost_usd=t.total_estimated_cost_usd,
                **_cov(t.id),
            )
            for t, agent_name in rows
        ],
    )
