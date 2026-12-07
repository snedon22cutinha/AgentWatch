from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.models import Agent
from app.schemas.agent import AgentCreate, AgentUpdate
from app.services.projects import get_owned_project, get_readable_project

_DUPLICATE = "An agent with this name already exists in the project"


async def _get_agent(session: AsyncSession, project_id: uuid.UUID, agent_id: uuid.UUID) -> Agent:
    agent = await session.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.project_id == project_id)
    )
    if agent is None:
        raise NotFoundError("Agent not found")
    return agent


async def create_agent(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, data: AgentCreate
) -> Agent:
    await get_owned_project(session, owner_id, project_id)
    agent = Agent(project_id=project_id, **data.model_dump())
    session.add(agent)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(_DUPLICATE) from exc
    return agent


async def list_agents(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, limit: int, offset: int
) -> tuple[list[Agent], int]:
    await get_readable_project(session, owner_id, project_id)
    total = await session.scalar(
        select(func.count()).select_from(Agent).where(Agent.project_id == project_id)
    )
    rows = await session.scalars(
        select(Agent)
        .where(Agent.project_id == project_id)
        .order_by(Agent.created_at.desc(), Agent.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0


async def get_agent(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, agent_id: uuid.UUID
) -> Agent:
    await get_readable_project(session, owner_id, project_id)
    return await _get_agent(session, project_id, agent_id)


async def update_agent(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    data: AgentUpdate,
) -> Agent:
    await get_owned_project(session, owner_id, project_id)
    agent = await _get_agent(session, project_id, agent_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(agent, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(_DUPLICATE) from exc
    await session.refresh(agent)
    return agent


async def delete_agent(
    session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID, agent_id: uuid.UUID
) -> None:
    await get_owned_project(session, owner_id, project_id)
    agent = await _get_agent(session, project_id, agent_id)
    await session.delete(agent)
    await session.commit()
