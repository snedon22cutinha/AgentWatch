from __future__ import annotations

import uuid

from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.models import Project, ProjectMember, User
from app.schemas.project import MemberRead, ProjectCreate, ProjectRead, ProjectUpdate
from app.services.users import normalize_email


def project_read(project: Project, user_id: uuid.UUID) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        name=project.name,
        description=project.description,
        is_demo=project.is_demo,
        retention_days=project.retention_days,
        role="owner" if project.owner_id == user_id else "viewer",
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def readable_by(user_id: uuid.UUID) -> ColumnElement[bool]:
    """SQL condition on ``Project``: the user owns it or is a member."""
    return or_(
        Project.owner_id == user_id,
        exists().where(ProjectMember.project_id == Project.id, ProjectMember.user_id == user_id),
    )


async def get_readable_project(
    session: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID
) -> Project:
    """For read access (owner or member). Anyone else sees the same 404 as for a missing one."""
    project = await session.scalar(
        select(Project).where(Project.id == project_id, readable_by(user_id))
    )
    if project is None:
        raise NotFoundError("Project not found")
    return project


async def get_owned_project(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID
) -> Project:
    """For changes: the owner only. Members get 403, everyone else 404."""
    project = await get_readable_project(session, owner_id, project_id)
    if project.owner_id != owner_id:
        raise PermissionDeniedError("Only the project owner can do that")
    return project


async def create_project(
    session: AsyncSession, owner_id: uuid.UUID, data: ProjectCreate
) -> Project:
    project = Project(
        owner_id=owner_id, name=data.name, description=data.description, is_demo=data.is_demo
    )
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
        select(func.count()).select_from(Project).where(readable_by(owner_id))
    )
    rows = await session.scalars(
        select(Project)
        .where(readable_by(owner_id))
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


async def list_members(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID
) -> list[MemberRead]:
    await get_owned_project(session, owner_id, project_id)
    rows = await session.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
        .order_by(User.email)
    )
    return [
        MemberRead(user_id=u.id, email=u.email, full_name=u.full_name, added_at=m.created_at)
        for m, u in rows
    ]


async def add_member(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, email: str
) -> MemberRead:
    """Give an existing account read-only access."""
    await get_owned_project(session, owner_id, project_id)
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None or not user.is_active:
        raise NotFoundError("No account with that email. Ask them to register first.")
    if user.id == owner_id:
        raise ConflictError("You already own this project")
    member = ProjectMember(project_id=project_id, user_id=user.id)
    session.add(member)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("That user already has access") from exc
    await session.refresh(member)
    return MemberRead(
        user_id=user.id, email=user.email, full_name=user.full_name, added_at=member.created_at
    )


async def remove_member(
    session: AsyncSession, actor_id: uuid.UUID, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """The owner can remove anyone; a member can remove only themselves (leave)."""
    if actor_id == user_id:
        await get_readable_project(session, actor_id, project_id)
    else:
        await get_owned_project(session, actor_id, project_id)
    member = await session.get(ProjectMember, (project_id, user_id))
    if member is None:
        raise NotFoundError("Member not found")
    await session.delete(member)
    await session.commit()
