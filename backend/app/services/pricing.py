"""Model price table: lookup (with versioning) and management.

No prices ship with the application. Every entry is entered deliberately (project API or the
operator CLI) so that no cost estimate rests on a number nobody checked.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import ModelPricing
from app.schemas.pricing import PricingCreate, PricingUpdate
from app.services.projects import get_owned_project, get_readable_project


def normalize_provider(provider: str) -> str:
    return provider.strip().lower()


def normalize_model(model: str) -> str:
    return model.strip().lower().removeprefix("models/")


async def resolve_pricing(
    session: AsyncSession,
    project_id: uuid.UUID,
    provider: str,
    model: str,
    at: datetime,
) -> ModelPricing | None:
    """The price entry that applied to ``provider``/``model`` at time ``at``, or None.

    Preference order: project-specific over global; exact model match over opt-in prefix match;
    longer prefix; later ``effective_from``. A model with no matching entry is never priced
    "by similarity" -- prefix matching only happens for entries explicitly marked ``match_prefix``.
    """
    wanted = normalize_model(model)
    rows = await session.scalars(
        select(ModelPricing).where(
            or_(ModelPricing.project_id == project_id, ModelPricing.project_id.is_(None)),
            ModelPricing.provider == normalize_provider(provider),
            ModelPricing.effective_from <= at,
            or_(ModelPricing.effective_to.is_(None), ModelPricing.effective_to > at),
        )
    )
    candidates = [
        r for r in rows if r.model == wanted or (r.match_prefix and wanted.startswith(r.model))
    ]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda r: (
            r.project_id is not None,
            not r.match_prefix,
            len(r.model),
            r.effective_from,
        ),
    )


async def create_pricing(
    session: AsyncSession, project_id: uuid.UUID | None, data: PricingCreate
) -> ModelPricing:
    """Add the next price version for a provider+model (append-only history)."""
    provider, model = normalize_provider(data.provider), normalize_model(data.model)
    effective_from = data.effective_from or datetime.now(UTC)

    scope = (
        ModelPricing.project_id.is_(None)
        if project_id is None
        else ModelPricing.project_id == project_id
    )
    same_key = (
        scope,
        ModelPricing.provider == provider,
        ModelPricing.model == model,
        ModelPricing.match_prefix == data.match_prefix,
    )
    latest = await session.scalar(
        select(ModelPricing).where(*same_key).order_by(ModelPricing.effective_from.desc()).limit(1)
    )
    version = 1
    if latest is not None:
        if effective_from <= latest.effective_from:
            raise ConflictError(
                "A price for this provider/model already starts at or after that time. "
                "Pricing history is append-only: use a later effective_from.",
                {"latest_effective_from": latest.effective_from.isoformat()},
            )
        version = latest.version + 1
        # close every still-open earlier entry at the moment the new one starts
        open_rows = await session.scalars(
            select(ModelPricing).where(
                *same_key,
                or_(
                    ModelPricing.effective_to.is_(None), ModelPricing.effective_to > effective_from
                ),
            )
        )
        for row in open_rows:
            row.effective_to = effective_from

    entry = ModelPricing(
        project_id=project_id,
        provider=provider,
        model=model,
        match_prefix=data.match_prefix,
        input_price_per_mtok=data.input_price_per_mtok,
        output_price_per_mtok=data.output_price_per_mtok,
        cached_input_price_per_mtok=data.cached_input_price_per_mtok,
        version=version,
        effective_from=effective_from,
        source_note=data.source_note,
    )
    session.add(entry)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("This price entry already exists") from exc
    return entry


async def create_project_pricing(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, data: PricingCreate
) -> ModelPricing:
    await get_owned_project(session, owner_id, project_id)
    return await create_pricing(session, project_id, data)


async def list_pricing(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    limit: int,
    offset: int,
    *,
    provider: str | None = None,
    model: str | None = None,
) -> tuple[list[ModelPricing], int]:
    """The project's own entries plus the (read-only) global defaults."""
    await get_readable_project(session, owner_id, project_id)
    conditions = [or_(ModelPricing.project_id == project_id, ModelPricing.project_id.is_(None))]
    if provider:
        conditions.append(ModelPricing.provider == normalize_provider(provider))
    if model:
        conditions.append(ModelPricing.model == normalize_model(model))
    total = await session.scalar(select(func.count()).select_from(ModelPricing).where(*conditions))
    rows = await session.scalars(
        select(ModelPricing)
        .where(*conditions)
        .order_by(
            ModelPricing.provider,
            ModelPricing.model,
            ModelPricing.project_id.is_(None),
            ModelPricing.version.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0


async def get_visible_pricing(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, pricing_id: uuid.UUID
) -> ModelPricing:
    await get_readable_project(session, owner_id, project_id)
    entry = await session.scalar(
        select(ModelPricing).where(
            ModelPricing.id == pricing_id,
            or_(ModelPricing.project_id == project_id, ModelPricing.project_id.is_(None)),
        )
    )
    if entry is None:
        raise NotFoundError("Pricing entry not found")
    return entry


async def update_pricing(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    pricing_id: uuid.UUID,
    data: PricingUpdate,
) -> ModelPricing:
    await get_owned_project(session, owner_id, project_id)
    entry = await get_visible_pricing(session, owner_id, project_id, pricing_id)
    if entry.project_id is None:
        raise PermissionDeniedError("Global pricing is managed by the operator, not per project")
    changes = data.model_dump(exclude_unset=True)
    if "effective_to" in changes:
        end = changes["effective_to"]
        if end is None:
            raise BadRequestError("A retired price cannot be re-opened; add a new version instead")
        if end <= entry.effective_from:
            raise BadRequestError("effective_to must be after effective_from")
        entry.effective_to = end
    if "source_note" in changes:
        entry.source_note = changes["source_note"]
    await session.commit()
    await session.refresh(entry)
    return entry


async def load_global_pricing(
    session: AsyncSession, entries: Iterable[PricingCreate]
) -> list[ModelPricing]:
    """Operator import of global default prices (used by the CLI)."""
    return [await create_pricing(session, None, entry) for entry in entries]
