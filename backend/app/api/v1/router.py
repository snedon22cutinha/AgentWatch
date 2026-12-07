from fastapi import APIRouter

from app.api.v1.routes import (
    agents,
    analytics,
    api_keys,
    auth,
    errors,
    evaluations,
    health,
    ingest,
    metrics,
    pricing,
    projects,
    traces,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(projects.router)
api_router.include_router(agents.router)
api_router.include_router(api_keys.router)
api_router.include_router(pricing.router)
api_router.include_router(metrics.router)
api_router.include_router(ingest.router)
api_router.include_router(traces.router)
api_router.include_router(errors.router)
api_router.include_router(analytics.router)
api_router.include_router(evaluations.router)
