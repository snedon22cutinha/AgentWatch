from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Cookie, Depends, Request, Response, status

from app.api.deps import AppSettings, CurrentUser, DbSession
from app.core import rate_limit
from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.security import create_access_token
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserRead
from app.services import sessions as session_service
from app.services import users as user_service

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "aw_refresh"
COOKIE_PATH = "/api/v1/auth"

RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE, max_length=200)]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def require_same_site(request: Request, settings: AppSettings) -> None:
    """CSRF guard for cookie-authenticated routes, on top of SameSite=Strict."""
    origin = request.headers.get("origin")
    if origin is None:  # not a browser cross-origin request
        return
    if origin in settings.cors_origin_list or urlsplit(origin).netloc == request.headers.get(
        "host"
    ):
        return
    raise PermissionDeniedError("Origin not allowed")


def _token_response(
    response: Response, user_id: uuid.UUID, refresh: str, expires_at: datetime, settings: Settings
) -> TokenResponse:
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=max(0, int((expires_at - datetime.now(UTC)).total_seconds())),
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    token, expires_in = create_access_token(user_id, settings)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(
    data: RegisterRequest, request: Request, session: DbSession, settings: AppSettings
) -> UserRead:
    await rate_limit.enforce(f"register:{_client_ip(request)}", settings.auth_rate_limit_per_minute)
    user = await user_service.register_user(session, data)
    return UserRead.model_validate(user)


@router.post("/login", response_model=TokenResponse)
async def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
) -> TokenResponse:
    # Limit by address and by account, so neither spraying nor guessing is cheap.
    limit = settings.auth_rate_limit_per_minute
    account = hashlib.sha256(user_service.normalize_email(data.email).encode()).hexdigest()[:32]
    await rate_limit.enforce(f"login-ip:{_client_ip(request)}", limit)
    await rate_limit.enforce(f"login-account:{account}", limit)
    user = await user_service.authenticate_user(session, data.email, data.password)
    refresh, expires_at = await session_service.start_session(session, user.id, settings)
    return _token_response(response, user.id, refresh, expires_at, settings)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(require_same_site)],
    summary="Exchange the refresh cookie for a new access token",
)
async def refresh(
    response: Response,
    session: DbSession,
    settings: AppSettings,
    token: RefreshCookie = None,
) -> TokenResponse:
    if not token:
        raise AuthenticationError("Session has ended")
    user_id, next_token, expires_at = await session_service.rotate(session, token)
    return _token_response(response, user_id, next_token, expires_at, settings)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_same_site)],
)
async def logout(
    session: DbSession, settings: AppSettings, token: RefreshCookie = None
) -> Response:
    if token:
        await session_service.end_session(session, token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    return response


@router.get("/me", response_model=UserRead)
async def me(current_user: CurrentUser) -> UserRead:
    return UserRead.model_validate(current_user)
