from fastapi import APIRouter

from app.api.v1.routes import agents, api_keys, auth, health, projects

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(projects.router)
api_router.include_router(agents.router)
api_router.include_router(api_keys.router)
