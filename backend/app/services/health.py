from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.schemas.health import DependencyCheck

logger = logging.getLogger(__name__)


async def check_database(session: AsyncSession) -> DependencyCheck:
    try:
        await session.execute(text("SELECT 1"))
        return DependencyCheck(status="ok")
    except Exception:
        logger.exception("Database readiness check failed")
        return DependencyCheck(status="error", detail="database unreachable")


async def check_redis(settings: Settings) -> DependencyCheck:
    if not settings.redis_url:
        return DependencyCheck(status="skipped", detail="REDIS_URL not configured")
    from redis.asyncio import Redis

    client = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        await client.ping()
        return DependencyCheck(status="ok")
    except Exception:
        logger.exception("Redis readiness check failed")
        return DependencyCheck(status="error", detail="redis unreachable")
    finally:
        await client.aclose()
