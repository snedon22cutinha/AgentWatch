from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import BodyLimitMiddleware, SecurityHeadersMiddleware
from app.db.session import dispose_engine

_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    production = settings.environment == "production"

    app = FastAPI(
        title="AgentWatch API",
        version="0.1.0",
        description="AI agent observability and monitoring platform.",
        lifespan=lifespan,
        # The interactive docs and schema are for development.
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    # The last middleware added is outermost: CORS must wrap the body limit so that a 413
    # is still readable by the dashboard.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.environment == "production")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        given = request.headers.get("X-Request-ID", "")
        # Echo a caller's id only if it is short and plain.
        response.headers["X-Request-ID"] = (
            given if _REQUEST_ID.fullmatch(given) else uuid.uuid4().hex
        )
        return response

    register_exception_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
