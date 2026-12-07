from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User
from app.schemas.common import PageParams
from app.services.users import get_user

_bearer = HTTPBearer(auto_error=False, description="JWT access token from /auth/login")

DbSession = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Pagination = Annotated[PageParams, Depends()]


async def get_current_user(
    session: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise AuthenticationError("Not authenticated")
    user_id = decode_access_token(credentials.credentials, settings)
    user = await get_user(session, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Invalid token")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
