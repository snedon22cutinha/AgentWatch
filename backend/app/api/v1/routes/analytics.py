from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession, Pagination
from app.api.v1.routes.metrics import TimeWindow
from app.models import EvaluationDimension
from app.schemas.analytics import (
    AnalyticsSummary,
    Breakdown,
    Interval,
    LowScore,
    Metric,
    QualityResponse,
    TimeSeries,
)
from app.schemas.common import Page
from app.services import analytics as svc

router = APIRouter(prefix="/projects/{project_id}/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummary, summary="Headline numbers for a window")
async def summary(
    project_id: uuid.UUID, user: CurrentUser, session: DbSession, window: TimeWindow
) -> AnalyticsSummary:
    return await svc.summary(session, user.id, project_id, window)


@router.get("/timeseries", response_model=TimeSeries, summary="One metric bucketed over time (UTC)")
async def timeseries(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    metric: Metric,
    interval: Annotated[Interval, Query()] = "day",
    model: Annotated[str | None, Query(max_length=160, description="tokens/cost only")] = None,
    provider: Annotated[str | None, Query(max_length=80, description="tokens/cost only")] = None,
) -> TimeSeries:
    return await svc.timeseries(
        session,
        user.id,
        project_id,
        window,
        metric,
        interval,
        model=model,
        provider=provider,
    )


@router.get(
    "/breakdown", response_model=Breakdown, summary="Counts, latency, tokens, cost per group"
)
async def breakdown(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    by: Literal["model", "span_name", "tool", "status"],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Breakdown:
    return await svc.breakdown(session, user.id, project_id, window, by, limit)


@router.get(
    "/quality",
    response_model=QualityResponse,
    summary="Average quality score per dimension: overall, over time and per model",
)
async def quality(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    interval: Annotated[Interval, Query()] = "day",
) -> QualityResponse:
    return await svc.quality(session, user.id, project_id, window, interval)


@router.get(
    "/quality/low-scores",
    response_model=Page[LowScore],
    summary="Lowest-scoring completed evaluations, worst first",
)
async def low_scores(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    page: Pagination,
    max_score: Annotated[float, Query(ge=0, le=1)] = 0.5,
    dimension: EvaluationDimension | None = None,
) -> Page[LowScore]:
    return await svc.low_scores(
        session,
        user.id,
        project_id,
        window,
        max_score=max_score,
        dimension=dimension,
        limit=page.limit,
        offset=page.offset,
    )
