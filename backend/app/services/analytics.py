"""Analytics over stored telemetry (summary, time series, breakdowns, quality)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, literal, null, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError
from app.models import (
    CostStatus,
    Evaluation,
    EvaluationDimension,
    EvaluationStatus,
    Span,
    SpanKind,
    SpanStatus,
    Trace,
    TraceStatus,
)
from app.schemas.analytics import (
    AnalyticsSummary,
    Breakdown,
    BreakdownRow,
    DimensionScore,
    Interval,
    LowScore,
    Metric,
    QualityByModel,
    QualityPoint,
    QualityResponse,
    SeriesPoint,
    TimeSeries,
    TraceCounts,
)
from app.schemas.common import Page
from app.schemas.metrics import CostTotals, TokenTotals, Window
from app.services.metrics import (
    _count_where,
    _f,
    _is_llm,
    _latency,
    _latency_columns,
    _span_filter,
    _span_total,
    _trace_filter,
)
from app.services.projects import get_readable_project

MAX_BUCKETS = 1000
_STEP = {"hour": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(weeks=1)}


def _rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _floor(ts: datetime, interval: str) -> datetime:
    ts = ts.astimezone(UTC)
    if interval == "hour":
        return ts.replace(minute=0, second=0, microsecond=0)
    day = ts.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday()) if interval == "week" else day  # ISO weeks (Mon)


def buckets(w: Window, interval: str) -> list[datetime]:
    step, cur, out = _STEP[interval], _floor(w.start, interval), []
    while cur < w.end.astimezone(UTC):
        out.append(cur)
        cur += step
        if len(out) > MAX_BUCKETS:
            raise BadRequestError(
                f"That window has more than {MAX_BUCKETS} {interval} buckets; "
                "use a coarser interval or a shorter window"
            )
    return out


def _bucket(column: Any, interval: str) -> Any:
    """UTC bucket start as timestamptz (independent of the DB session time zone)."""
    return func.timezone("UTC", func.date_trunc(interval, func.timezone("UTC", column)))


# -- quality ------------------------------------------------------------------------------------


def _eval_base(project_id: uuid.UUID, w: Window) -> tuple[Any, list[Any]]:
    """Completed, scored evaluations, timed by the span (or trace) they judge."""
    when = func.coalesce(Span.started_at, Trace.started_at)
    conds = [
        Evaluation.project_id == project_id,
        Evaluation.status == EvaluationStatus.COMPLETED,
        Evaluation.score.is_not(None),
        when >= w.start,
        when < w.end,
    ]
    return when, conds


def _joined(query: Any) -> Any:
    return (
        query.select_from(Evaluation)
        .outerjoin(Span, Span.id == Evaluation.span_id)
        .outerjoin(Trace, Trace.id == Evaluation.trace_id)
    )


def _all_dimensions(rows: dict[str, tuple[float, int]]) -> list[DimensionScore]:
    # Exactly the four allowed dimensions, always present.
    return [
        DimensionScore(
            dimension=d.value,
            avg_score=rows[d.value][0] if d.value in rows else None,
            count=rows[d.value][1] if d.value in rows else 0,
        )
        for d in EvaluationDimension
    ]


async def _overall_quality(
    session: AsyncSession, project_id: uuid.UUID, w: Window
) -> list[DimensionScore]:
    _, conds = _eval_base(project_id, w)
    rows = await session.execute(
        _joined(select(Evaluation.dimension, func.avg(Evaluation.score), func.count()))
        .where(*conds)
        .group_by(Evaluation.dimension)
    )
    return _all_dimensions({d.value: (float(a), n) for d, a, n in rows})


async def quality(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    w: Window,
    interval: Interval,
) -> QualityResponse:
    await get_readable_project(session, owner_id, project_id)
    buckets(w, interval)  # validates the bucket count
    when, conds = _eval_base(project_id, w)
    bucket = _bucket(when, interval)
    series = await session.execute(
        _joined(select(bucket, Evaluation.dimension, func.avg(Evaluation.score), func.count()))
        .where(*conds)
        .group_by(bucket, Evaluation.dimension)
        .order_by(bucket, Evaluation.dimension)
    )
    by_model = await session.execute(
        _joined(
            select(
                Span.provider,
                Span.model,
                Evaluation.dimension,
                func.avg(Evaluation.score),
                func.count(),
            )
        )
        .where(*conds)
        .group_by(Span.provider, Span.model, Evaluation.dimension)
        .order_by(Span.model.asc().nulls_last(), Evaluation.dimension)
    )
    return QualityResponse(
        window=w,
        interval=interval,
        overall=await _overall_quality(session, project_id, w),
        timeseries=[
            QualityPoint(bucket_start=b, dimension=d.value, avg_score=float(a), count=n)
            for b, d, a, n in series
        ],
        by_model=[
            QualityByModel(provider=p, model=m, dimension=d.value, avg_score=float(a), count=n)
            for p, m, d, a, n in by_model
        ],
    )


async def low_scores(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    w: Window,
    *,
    max_score: float,
    dimension: EvaluationDimension | None,
    limit: int,
    offset: int,
) -> Page[LowScore]:
    """Evaluations scoring at or below ``max_score``, worst first."""
    await get_readable_project(session, owner_id, project_id)
    when, conds = _eval_base(project_id, w)
    conds.append(Evaluation.score <= max_score)
    if dimension is not None:
        conds.append(Evaluation.dimension == dimension)
    total = await session.scalar(_joined(select(func.count())).where(*conds))
    rows = await session.execute(
        _joined(
            select(
                Evaluation,
                Trace.name.label("trace_name"),
                Span.name.label("span_name"),
                Span.provider,
                Span.model,
                when.label("occurred_at"),
            )
        )
        .where(*conds)
        .order_by(Evaluation.score, when.desc(), Evaluation.id)
        .limit(limit)
        .offset(offset)
    )
    items = [
        LowScore(
            evaluation_id=r.Evaluation.id,
            trace_id=r.Evaluation.trace_id,
            trace_name=r.trace_name,
            span_id=r.Evaluation.span_id,
            span_name=r.span_name,
            provider=r.provider,
            model=r.model,
            dimension=r.Evaluation.dimension.value,
            score=r.Evaluation.score,
            rationale=r.Evaluation.rationale,
            evaluator_version=r.Evaluation.evaluator_version,
            occurred_at=r.occurred_at,
        )
        for r in rows
    ]
    return Page(items=items, total=total or 0, limit=limit, offset=offset)


# -- summary ------------------------------------------------------------------------------------


async def summary(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, w: Window
) -> AnalyticsSummary:
    await get_readable_project(session, owner_id, project_id)
    t = (
        await session.execute(
            select(
                func.count().label("total"),
                _count_where(Trace.status == TraceStatus.SUCCESS).label("success"),
                _count_where(Trace.status == TraceStatus.ERROR).label("error"),
                _count_where(Trace.status == TraceStatus.RUNNING).label("running"),
            ).where(
                Trace.project_id == project_id,
                Trace.started_at >= w.start,
                Trace.started_at < w.end,
            )
        )
    ).one()
    lat = (
        await session.execute(
            select(*_latency_columns(Trace.duration_ms)).where(*_trace_filter(project_id, w))
        )
    ).one()
    s = (
        await session.execute(
            select(
                _count_where(Span.status == SpanStatus.ERROR).label("span_errors"),
                func.sum(Span.input_tokens).label("tok_in"),
                func.sum(Span.output_tokens).label("tok_out"),
                func.sum(_span_total).label("tok_total"),
                func.sum(Span.cached_input_tokens).label("cached"),
                func.sum(Span.reasoning_tokens).label("reasoning"),
                func.sum(Span.estimated_cost_usd).label("est"),
                func.sum(Span.reported_cost_usd).label("rep"),
                _count_where(Span.cost_status == CostStatus.ESTIMATED).label("estimated"),
                _count_where(Span.cost_status == CostStatus.NO_PRICING).label("no_price"),
                _count_where(Span.cost_status == CostStatus.NO_USAGE).label("no_usage"),
                _count_where(Span.reported_cost_usd.is_not(None)).label("reported"),
            ).where(*_span_filter(project_id, w))
        )
    ).one()
    return AnalyticsSummary(
        window=w,
        traces=TraceCounts(
            total=t.total,
            success=t.success,
            error=t.error,
            running=t.running,
            success_rate=_rate(t.success, t.success + t.error),
        ),
        span_errors=s.span_errors,
        latency=_latency(lat),
        tokens=TokenTotals(
            input_tokens=s.tok_in,
            output_tokens=s.tok_out,
            total_tokens=s.tok_total,
            cached_input_tokens=s.cached,
            reasoning_tokens=s.reasoning,
        ),
        cost=CostTotals(
            estimated_cost_usd=s.est,
            reported_cost_usd=s.rep,
            estimated_spans=s.estimated,
            no_pricing_spans=s.no_price,
            no_usage_spans=s.no_usage,
            reported_cost_spans=s.reported,
        ),
        unknown_cost_spans=s.no_price + s.no_usage,
        quality=await _overall_quality(session, project_id, w),
    )


# -- time series --------------------------------------------------------------------------------

_UNITS = {
    "traces": "count",
    "errors": "count",
    "success_rate": "ratio",
    "latency_p95": "ms",
    "tokens": "tokens",
    "cost": "usd",
}


async def timeseries(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    w: Window,
    metric: Metric,
    interval: Interval,
    *,
    model: str | None = None,
    provider: str | None = None,
) -> TimeSeries:
    await get_readable_project(session, owner_id, project_id)
    if (model is not None or provider is not None) and metric not in ("tokens", "cost"):
        raise BadRequestError("`model` and `provider` only apply to the tokens and cost metrics")
    starts = buckets(w, interval)
    values: dict[datetime, float | None] = {}

    if metric in ("traces", "errors", "success_rate", "latency_p95"):
        b = _bucket(Trace.started_at, interval)
        query = (
            select(
                b.label("b"),
                func.count().label("n"),
                _count_where(Trace.status == TraceStatus.ERROR).label("err"),
                _count_where(Trace.status == TraceStatus.SUCCESS).label("ok"),
                func.percentile_cont(0.95).within_group(Trace.duration_ms).label("p95"),
            )
            .where(
                Trace.project_id == project_id,
                Trace.started_at >= w.start,
                Trace.started_at < w.end,
            )
            .group_by(b)
        )
        for r in await session.execute(query):
            values[r.b] = {
                "traces": float(r.n),
                "errors": float(r.err),
                "success_rate": _rate(r.ok, r.ok + r.err),
                "latency_p95": _f(r.p95),
            }[metric]
    else:
        b = _bucket(Span.started_at, interval)
        column = func.sum(_span_total) if metric == "tokens" else func.sum(Span.estimated_cost_usd)
        conds = [*_span_filter(project_id, w), _is_llm]
        if model is not None:
            conds.append(Span.model == model)  # exact stored name, as listed by /breakdown
        if provider is not None:
            conds.append(Span.provider == provider)
        query = select(b.label("b"), column.label("v")).where(*conds).group_by(b)
        for r in await session.execute(query):
            values[r.b] = _f(r.v)

    empty = 0.0 if metric in ("traces", "errors") else None  # a count of nothing is a real 0
    return TimeSeries(
        window=w,
        metric=metric,
        interval=interval,
        unit=_UNITS[metric],
        points=[SeriesPoint(bucket_start=s, value=values.get(s, empty)) for s in starts],
    )


# -- breakdown ----------------------------------------------------------------------------------


def _row(r: Any, **extra: Any) -> BreakdownRow:
    return BreakdownRow(
        count=r.n,
        error_count=r.errors,
        error_rate=_rate(r.errors, r.n),
        avg_ms=_f(r.avg_ms),
        p50_ms=_f(r.p50_ms),
        p95_ms=_f(r.p95_ms),
        max_ms=_f(r.max_ms),
        input_tokens=r.tok_in,
        output_tokens=r.tok_out,
        total_tokens=r.tok_total,
        estimated_cost_usd=_f(r.est),
        reported_cost_usd=_f(r.rep),
        no_pricing_spans=r.no_price,
        no_usage_spans=r.no_usage,
        **extra,
    )


def _span_columns() -> list[Any]:
    d = Span.duration_ms
    return [
        func.count().label("n"),
        _count_where(Span.status == SpanStatus.ERROR).label("errors"),
        func.avg(d).label("avg_ms"),
        func.percentile_cont(0.5).within_group(d).label("p50_ms"),
        func.percentile_cont(0.95).within_group(d).label("p95_ms"),
        func.max(d).label("max_ms"),
        func.sum(Span.input_tokens).label("tok_in"),
        func.sum(Span.output_tokens).label("tok_out"),
        func.sum(_span_total).label("tok_total"),
        func.sum(Span.estimated_cost_usd).label("est"),
        func.sum(Span.reported_cost_usd).label("rep"),
        _count_where(Span.cost_status == CostStatus.NO_PRICING).label("no_price"),
        _count_where(Span.cost_status == CostStatus.NO_USAGE).label("no_usage"),
    ]


async def breakdown(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    w: Window,
    by: str,
    limit: int,
) -> Breakdown:
    await get_readable_project(session, owner_id, project_id)
    items: list[BreakdownRow]
    if by == "status":  # traces by outcome
        d = Trace.duration_ms
        rows = await session.execute(
            select(
                Trace.status.label("k"),
                func.count().label("n"),
                _count_where(Trace.status == TraceStatus.ERROR).label("errors"),
                func.avg(d).label("avg_ms"),
                func.percentile_cont(0.5).within_group(d).label("p50_ms"),
                func.percentile_cont(0.95).within_group(d).label("p95_ms"),
                func.max(d).label("max_ms"),
                func.sum(Trace.total_input_tokens).label("tok_in"),
                func.sum(Trace.total_output_tokens).label("tok_out"),
                func.sum(Trace.total_input_tokens + Trace.total_output_tokens).label("tok_total"),
                func.sum(Trace.total_estimated_cost_usd).label("est"),
                null().label("rep"),
                literal(0).label("no_price"),
                literal(0).label("no_usage"),
            )
            .where(
                Trace.project_id == project_id,
                Trace.started_at >= w.start,
                Trace.started_at < w.end,
            )
            .group_by(Trace.status)
            .order_by(func.count().desc(), Trace.status)
            .limit(limit)
        )
        items = [_row(r, key=r.k.value) for r in rows]
    elif by == "model":
        rows = await session.execute(
            select(Span.provider, Span.model, *_span_columns())
            .where(*_span_filter(project_id, w), _is_llm)
            .group_by(Span.provider, Span.model)
            .order_by(func.count().desc(), Span.provider, Span.model)
            .limit(limit)
        )
        items = [_row(r, key=r.model, provider=r.provider) for r in rows]
    else:  # span_name (all spans) or tool (tool + api calls)
        conds = [*_span_filter(project_id, w)]
        if by == "tool":
            conds.append(Span.kind.in_([SpanKind.TOOL, SpanKind.API]))
        rows = await session.execute(
            select(Span.name, Span.kind, *_span_columns())
            .where(*conds)
            .group_by(Span.name, Span.kind)
            .order_by(func.count().desc(), Span.name, Span.kind)
            .limit(limit)
        )
        items = [_row(r, key=r.name, kind=r.kind.value) for r in rows]
    return Breakdown(window=w, by=by, items=items)  # type: ignore[arg-type]
