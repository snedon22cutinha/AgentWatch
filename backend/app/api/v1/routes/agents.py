from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.schemas.agent import AgentCreate, AgentRead, AgentUpdate
from app.schemas.common import Page
from app.services import agents as agent_service

router = APIRouter(prefix="/projects/{project_id}/agents", tags=["agents"])


@router.post("", response_model=AgentRead, status_code=status.HTTP_201_CREATED)
async def register_agent(
    project_id: uuid.UUID, data: AgentCreate, user: CurrentUser, session: DbSession
) -> AgentRead:
    return AgentRead.model_validate(
        await agent_service.create_agent(session, user.id, project_id, data)
    )


@router.get("", response_model=Page[AgentRead])
async def list_agents(
    project_id: uuid.UUID, user: CurrentUser, session: DbSession, page: Pagination
) -> Page[AgentRead]:
    items, total = await agent_service.list_agents(
        session, user.id, project_id, page.limit, page.offset
    )
    return Page(
        items=[AgentRead.model_validate(a) for a in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{agent_id}", response_model=AgentRead)
async def get_agent(
    project_id: uuid.UUID, agent_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> AgentRead:
    return AgentRead.model_validate(
        await agent_service.get_agent(session, user.id, project_id, agent_id)
    )


@router.patch("/{agent_id}", response_model=AgentRead)
async def update_agent(
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    data: AgentUpdate,
    user: CurrentUser,
    session: DbSession,
) -> AgentRead:
    return AgentRead.model_validate(
        await agent_service.update_agent(session, user.id, project_id, agent_id, data)
    )


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    project_id: uuid.UUID, agent_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> Response:
    await agent_service.delete_agent(session, user.id, project_id, agent_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
