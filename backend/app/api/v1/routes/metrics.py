from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession
from app.schemas.metrics import (
    AgentCostResponse,
    LatencyResponse,
    ModelCostResponse,
    SlowestResponse,
    SummaryResponse,
    Window,
)
from app.services import metrics as metrics_service

router = APIRouter(prefix="/projects/{project_id}/metrics", tags=["metrics"])


def _window(
    start: Annotated[
        datetime | None,
        Query(
            alias="from",
            description="Window start (ISO-8601 with timezone). Default: 7 days before `to`.",
        ),
    ] = None,
    end: Annotated[
        datetime | None, Query(alias="to", description="Window end, exclusive. Default: now.")
    ] = None,
) -> Window:
    return metrics_service.resolve_window(start, end)


TimeWindow = Annotated[Window, Depends(_window)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/summary", response_model=SummaryResponse, summary="Tokens, cost and latency totals")
async def summary(
    project_id: uuid.UUID, user: CurrentUser, session: DbSession, window: TimeWindow
) -> SummaryResponse:
    return await metrics_service.summary(session, user.id, project_id, window)


@router.get(
    "/latency",
    response_model=LatencyResponse,
    summary="Trace latency and span latency by kind (tool, api, llm, ...)",
)
async def latency(
    project_id: uuid.UUID, user: CurrentUser, session: DbSession, window: TimeWindow
) -> LatencyResponse:
    return await metrics_service.latency(session, user.id, project_id, window)


@router.get("/cost/by-model", response_model=ModelCostResponse)
async def cost_by_model(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    limit: Limit = 50,
) -> ModelCostResponse:
    return await metrics_service.cost_by_model(session, user.id, project_id, window, limit)


@router.get("/cost/by-agent", response_model=AgentCostResponse)
async def cost_by_agent(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    limit: Limit = 50,
) -> AgentCostResponse:
    return await metrics_service.cost_by_agent(session, user.id, project_id, window, limit)


@router.get("/slowest", response_model=SlowestResponse, summary="Slowest traces by duration")
async def slowest(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    window: TimeWindow,
    limit: Limit = 10,
) -> SlowestResponse:
    return await metrics_service.slowest_traces(session, user.id, project_id, window, limit)
