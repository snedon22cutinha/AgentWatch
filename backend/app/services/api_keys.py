from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security import generate_api_key, hash_api_key
from app.models import ApiKey
from app.schemas.api_key import ApiKeyCreate
from app.services.projects import get_owned_project


async def create_api_key(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, data: ApiKeyCreate
) -> tuple[ApiKey, str]:
    """Create a key and return (record, raw_key). The raw key is not stored anywhere."""
    await get_owned_project(session, owner_id, project_id)
    raw, prefix, key_hash = generate_api_key()
    key = ApiKey(project_id=project_id, name=data.name, key_prefix=prefix, key_hash=key_hash)
    session.add(key)
    await session.commit()
    return key, raw


async def list_api_keys(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, limit: int, offset: int
) -> tuple[list[ApiKey], int]:
    await get_owned_project(session, owner_id, project_id)
    total = await session.scalar(
        select(func.count()).select_from(ApiKey).where(ApiKey.project_id == project_id)
    )
    rows = await session.scalars(
        select(ApiKey)
        .where(ApiKey.project_id == project_id)
        .order_by(ApiKey.created_at.desc(), ApiKey.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0


async def revoke_api_key(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, key_id: uuid.UUID
) -> ApiKey:
    """Revoke a key. Idempotent: revoking again keeps the original revocation time."""
    await get_owned_project(session, owner_id, project_id)
    key = await session.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.project_id == project_id)
    )
    if key is None:
        raise NotFoundError("API key not found")
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        await session.commit()
    return key


async def authenticate_api_key(session: AsyncSession, raw_key: str) -> ApiKey | None:
    """Resolve a raw key to its (active) record, or None. Used by the ingestion API later."""
    key = await session.scalar(
        select(ApiKey)
        .where(ApiKey.key_hash == hash_api_key(raw_key))
        .execution_options(populate_existing=True)  # never trust a stale cached revoked_at
    )
    if key is None or key.revoked_at is not None:
        return None
    key.last_used_at = func.now()
    await session.commit()
    await session.refresh(key)
    return key
