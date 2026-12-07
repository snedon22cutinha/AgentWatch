from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession, Pagination
from app.schemas.common import Page
from app.schemas.query import ErrorGroup, ErrorOccurrence
from app.services import query as query_service

router = APIRouter(prefix="/projects/{project_id}/errors", tags=["errors"])


@router.get(
    "",
    response_model=Page[ErrorGroup],
    summary="Error log: errors grouped by type + normalised message",
)
async def list_error_groups(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    page: Pagination,
    start: Annotated[datetime | None, Query(alias="from")] = None,
    end: Annotated[datetime | None, Query(alias="to")] = None,
    error_type: Annotated[str | None, Query(max_length=200)] = None,
    q: Annotated[
        str | None, Query(max_length=200, description="Substring of the error message")
    ] = None,
    sort: Annotated[str, Query(description="last_seen | first_seen | count")] = "last_seen",
    order: Literal["asc", "desc"] = "desc",
) -> Page[ErrorGroup]:
    items, total = await query_service.list_error_groups(
        session,
        user.id,
        project_id,
        start=start,
        end=end,
        error_type=error_type,
        q=q,
        sort=sort,
        order=order,
        limit=page.limit,
        offset=page.offset,
    )
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get(
    "/{fingerprint}",
    response_model=Page[ErrorOccurrence],
    summary="Occurrences of one error group (newest first), with stack traces",
)
async def list_error_occurrences(
    project_id: uuid.UUID,
    fingerprint: str,
    user: CurrentUser,
    session: DbSession,
    page: Pagination,
) -> Page[ErrorOccurrence]:
    items, total = await query_service.list_error_occurrences(
        session, user.id, project_id, fingerprint, page.limit, page.offset
    )
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)
