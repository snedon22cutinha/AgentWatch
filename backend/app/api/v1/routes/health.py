from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.deps import AppSettings, DbSession
from app.schemas.health import HealthResponse, ReadinessResponse
from app.services.health import check_database, check_redis

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=HealthResponse, summary="Liveness check")
async def liveness() -> HealthResponse:
    return HealthResponse()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
    summary="Readiness check (database and Redis)",
)
async def readiness(session: DbSession, settings: AppSettings) -> ReadinessResponse | JSONResponse:
    checks = {
        "database": await check_database(session),
        "redis": await check_redis(settings),
    }
    ok = all(c.status in ("ok", "skipped") for c in checks.values())
    body = ReadinessResponse(status="ok" if ok else "unavailable", checks=checks)
    if ok:
        return body
    return JSONResponse(status_code=503, content=body.model_dump())
