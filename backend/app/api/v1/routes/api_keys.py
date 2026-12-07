from __future__ import annotations

import uuid

from fastapi import APIRouter, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated, ApiKeyRead
from app.schemas.common import Page
from app.services import api_keys as key_service

router = APIRouter(prefix="/projects/{project_id}/api-keys", tags=["api-keys"])


@router.post(
    "",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an API key (the raw key is returned only once)",
)
async def create_api_key(
    project_id: uuid.UUID, data: ApiKeyCreate, user: CurrentUser, session: DbSession
) -> ApiKeyCreated:
    key, raw = await key_service.create_api_key(session, user.id, project_id, data)
    return ApiKeyCreated(**ApiKeyRead.model_validate(key).model_dump(), key=raw)


@router.get("", response_model=Page[ApiKeyRead])
async def list_api_keys(
    project_id: uuid.UUID, user: CurrentUser, session: DbSession, page: Pagination
) -> Page[ApiKeyRead]:
    items, total = await key_service.list_api_keys(
        session, user.id, project_id, page.limit, page.offset
    )
    return Page(
        items=[ApiKeyRead.model_validate(k) for k in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/{key_id}/revoke",
    response_model=ApiKeyRead,
    summary="Revoke an API key (idempotent)",
)
async def revoke_api_key(
    project_id: uuid.UUID, key_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> ApiKeyRead:
    return ApiKeyRead.model_validate(
        await key_service.revoke_api_key(session, user.id, project_id, key_id)
    )
