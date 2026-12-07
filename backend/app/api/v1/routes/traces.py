from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession
from app.models import SpanKind, SpanStatus, TraceStatus
from app.schemas.query import CursorPage, SpanListItem, TraceDetail, TraceListItem
from app.services import query as query_service

router = APIRouter(tags=["traces"])

Start = Annotated[
    datetime | None,
    Query(
        alias="from", description="Only items started at/after this time (ISO-8601 with timezone)."
    ),
]
End = Annotated[
    datetime | None,
    Query(alias="to", description="Only items started before this time (exclusive)."),
]
Order = Annotated[Literal["asc", "desc"], Query(description="NULL values always sort last.")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[
    str | None, Query(max_length=500, description="`next_cursor` from the previous page.")
]
IncludeTotal = Annotated[
    bool, Query(description="Also return the total match count (extra COUNT).")
]
MinMs = Annotated[float | None, Query(ge=0, le=1e12)]


@router.get(
    "/projects/{project_id}/traces",
    response_model=CursorPage[TraceListItem],
    summary="List traces (filter, sort, cursor pagination)",
)
async def list_traces(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    start: Start = None,
    end: End = None,
    status: Annotated[list[TraceStatus] | None, Query()] = None,
    name: Annotated[
        str | None, Query(max_length=200, description="Substring, case-insensitive")
    ] = None,
    agent_id: uuid.UUID | None = None,
    model: Annotated[
        str | None, Query(max_length=160, description="Has an LLM span with this model")
    ] = None,
    min_duration_ms: MinMs = None,
    max_duration_ms: MinMs = None,
    has_error: bool | None = None,
    user_id: Annotated[str | None, Query(max_length=200)] = None,
    session_id: Annotated[str | None, Query(max_length=200)] = None,
    tag: Annotated[
        list[str] | None,
        Query(
            max_length=10,
            description="`key` (attribute present) or `key:value` (exact string match); "
            "repeatable, ANDed",
        ),
    ] = None,
    sort: Annotated[
        str, Query(description="started_at | duration_ms | cost | error_count | name")
    ] = "started_at",
    order: Order = "desc",
    cursor: Cursor = None,
    limit: Limit = 50,
    include_total: IncludeTotal = False,
) -> CursorPage[TraceListItem]:
    return await query_service.list_traces(
        session,
        user.id,
        project_id,
        start=start,
        end=end,
        statuses=status,
        name=name,
        agent_id=agent_id,
        model=model,
        min_duration_ms=min_duration_ms,
        max_duration_ms=max_duration_ms,
        has_error=has_error,
        user_id=user_id,
        session_id=session_id,
        tags=tag,
        sort=sort,
        order=order,
        cursor=cursor,
        limit=limit,
        include_total=include_total,
    )


@router.get(
    "/traces/{trace_id}",
    response_model=TraceDetail,
    summary="Trace with its full span tree, errors, costs and evaluations",
)
async def get_trace(trace_id: uuid.UUID, user: CurrentUser, session: DbSession) -> TraceDetail:
    return await query_service.get_trace_detail(session, user.id, trace_id)


@router.get(
    "/projects/{project_id}/spans",
    response_model=CursorPage[SpanListItem],
    summary="List spans (filter by kind, name, status, model, ...)",
)
async def list_spans(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    start: Start = None,
    end: End = None,
    kind: Annotated[list[SpanKind] | None, Query()] = None,
    status: Annotated[list[SpanStatus] | None, Query()] = None,
    name: Annotated[str | None, Query(max_length=200)] = None,
    model: Annotated[str | None, Query(max_length=160)] = None,
    trace_id: uuid.UUID | None = None,
    min_duration_ms: MinMs = None,
    max_duration_ms: MinMs = None,
    sort: Annotated[
        str, Query(description="started_at | duration_ms | cost | name")
    ] = "started_at",
    order: Order = "desc",
    cursor: Cursor = None,
    limit: Limit = 50,
    include_total: IncludeTotal = False,
) -> CursorPage[SpanListItem]:
    return await query_service.list_spans(
        session,
        user.id,
        project_id,
        start=start,
        end=end,
        kinds=kind,
        statuses=status,
        name=name,
        model=model,
        trace_id=trace_id,
        min_duration_ms=min_duration_ms,
        max_duration_ms=max_duration_ms,
        sort=sort,
        order=order,
        cursor=cursor,
        limit=limit,
        include_total=include_total,
    )
