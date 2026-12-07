from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.schemas.common import Page
from app.schemas.project import (
    MemberAdd,
    MemberRead,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
)
from app.services import projects as project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(data: ProjectCreate, user: CurrentUser, session: DbSession) -> ProjectRead:
    return project_service.project_read(
        await project_service.create_project(session, user.id, data), user.id
    )


@router.get("", response_model=Page[ProjectRead])
async def list_projects(
    user: CurrentUser, session: DbSession, page: Pagination
) -> Page[ProjectRead]:
    items, total = await project_service.list_projects(session, user.id, page.limit, page.offset)
    return Page(
        items=[project_service.project_read(p, user.id) for p in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(project_id: uuid.UUID, user: CurrentUser, session: DbSession) -> ProjectRead:
    return project_service.project_read(
        await project_service.get_readable_project(session, user.id, project_id), user.id
    )


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: uuid.UUID, data: ProjectUpdate, user: CurrentUser, session: DbSession
) -> ProjectRead:
    return project_service.project_read(
        await project_service.update_project(session, user.id, project_id, data), user.id
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, user: CurrentUser, session: DbSession) -> Response:
    await project_service.delete_project(session, user.id, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{project_id}/members", response_model=list[MemberRead])
async def list_members(
    project_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> list[MemberRead]:
    return await project_service.list_members(session, user.id, project_id)


@router.post(
    "/{project_id}/members", response_model=MemberRead, status_code=status.HTTP_201_CREATED
)
async def add_member(
    project_id: uuid.UUID, data: MemberAdd, user: CurrentUser, session: DbSession
) -> MemberRead:
    return await project_service.add_member(session, user.id, project_id, data.email)


@router.delete("/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    project_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> Response:
    await project_service.remove_member(session, user.id, project_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
