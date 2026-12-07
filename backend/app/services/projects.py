from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.models import Project
from app.schemas.project import ProjectCreate, ProjectUpdate


async def get_owned_project(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID
) -> Project:
    """Fetch a project the user owns. Other users' projects look identical to missing ones (404)."""
    project = await session.scalar(
        select(Project).where(Project.id == project_id, Project.owner_id == owner_id)
    )
    if project is None:
        raise NotFoundError("Project not found")
    return project


async def create_project(
    session: AsyncSession, owner_id: uuid.UUID, data: ProjectCreate
) -> Project:
    project = Project(owner_id=owner_id, name=data.name, description=data.description)
    session.add(project)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("You already have a project with this name") from exc
    return project


async def list_projects(
    session: AsyncSession, owner_id: uuid.UUID, limit: int, offset: int
) -> tuple[list[Project], int]:
    total = await session.scalar(
        select(func.count()).select_from(Project).where(Project.owner_id == owner_id)
    )
    rows = await session.scalars(
        select(Project)
        .where(Project.owner_id == owner_id)
        .order_by(Project.created_at.desc(), Project.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0


async def update_project(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, data: ProjectUpdate
) -> Project:
    project = await get_owned_project(session, owner_id, project_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("You already have a project with this name") from exc
    await session.refresh(project)
    return project


async def delete_project(session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID) -> None:
    project = await get_owned_project(session, owner_id, project_id)
    await session.delete(project)  # child rows are removed by ON DELETE CASCADE
    await session.commit()
