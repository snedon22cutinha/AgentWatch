from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.schemas.common import Page
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.services import projects as project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(data: ProjectCreate, user: CurrentUser, session: DbSession) -> ProjectRead:
    return ProjectRead.model_validate(await project_service.create_project(session, user.id, data))


@router.get("", response_model=Page[ProjectRead])
async def list_projects(
    user: CurrentUser, session: DbSession, page: Pagination
) -> Page[ProjectRead]:
    items, total = await project_service.list_projects(session, user.id, page.limit, page.offset)
    return Page(
        items=[ProjectRead.model_validate(p) for p in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(project_id: uuid.UUID, user: CurrentUser, session: DbSession) -> ProjectRead:
    return ProjectRead.model_validate(
        await project_service.get_owned_project(session, user.id, project_id)
    )


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: uuid.UUID, data: ProjectUpdate, user: CurrentUser, session: DbSession
) -> ProjectRead:
    return ProjectRead.model_validate(
        await project_service.update_project(session, user.id, project_id, data)
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, user: CurrentUser, session: DbSession) -> Response:
    await project_service.delete_project(session, user.id, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
