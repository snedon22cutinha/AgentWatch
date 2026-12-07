from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.schemas.common import Page
from app.schemas.pricing import (
    PricingCreate,
    PricingRead,
    PricingUpdate,
    RecalculateRequest,
    RecalculateResult,
)
from app.services import cost as cost_service
from app.services import pricing as pricing_service
from app.services.projects import get_owned_project

router = APIRouter(prefix="/projects/{project_id}/pricing", tags=["pricing"])


@router.post(
    "",
    response_model=PricingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a model price (creates the next version for that provider+model)",
)
async def create_pricing(
    project_id: uuid.UUID, data: PricingCreate, user: CurrentUser, session: DbSession
) -> PricingRead:
    entry = await pricing_service.create_project_pricing(session, user.id, project_id, data)
    return PricingRead.model_validate(entry)


@router.get(
    "",
    response_model=Page[PricingRead],
    summary="List this project's prices plus read-only global defaults",
)
async def list_pricing(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    page: Pagination,
    provider: str | None = Query(None, max_length=80),
    model: str | None = Query(None, max_length=160),
) -> Page[PricingRead]:
    items, total = await pricing_service.list_pricing(
        session, user.id, project_id, page.limit, page.offset, provider=provider, model=model
    )
    return Page(
        items=[PricingRead.model_validate(p) for p in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{pricing_id}", response_model=PricingRead)
async def get_pricing(
    project_id: uuid.UUID, pricing_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> PricingRead:
    return PricingRead.model_validate(
        await pricing_service.get_visible_pricing(session, user.id, project_id, pricing_id)
    )


@router.patch(
    "/{pricing_id}",
    response_model=PricingRead,
    summary="Retire a price (set effective_to) or edit its note; prices are immutable",
)
async def update_pricing(
    project_id: uuid.UUID,
    pricing_id: uuid.UUID,
    data: PricingUpdate,
    user: CurrentUser,
    session: DbSession,
) -> PricingRead:
    return PricingRead.model_validate(
        await pricing_service.update_pricing(session, user.id, project_id, pricing_id, data)
    )


@router.post(
    "/recalculate",
    response_model=RecalculateResult,
    summary="Estimate costs for spans that have none yet (e.g. after adding a price)",
)
async def recalculate(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    data: RecalculateRequest | None = None,
) -> RecalculateResult:
    await get_owned_project(session, user.id, project_id)
    counts = await cost_service.recalculate_project_costs(
        session, project_id, include_priced=bool(data and data.include_priced)
    )
    return RecalculateResult(**counts)
