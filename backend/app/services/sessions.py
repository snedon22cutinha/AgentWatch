"""Signed-in sessions: rotating refresh tokens.

Each refresh consumes the presented token and issues the next one in the same family. A token
presented again after it was consumed means it was copied, so the whole family is revoked.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthenticationError, RefreshConflictError
from app.core.security import generate_refresh_token, hash_refresh_token
from app.models import RefreshToken, User

logger = logging.getLogger(__name__)

# Two tabs refreshing at once is not theft: within this window a reuse is only refused.
REUSE_GRACE = timedelta(seconds=10)


def _add(
    session: AsyncSession, user_id: uuid.UUID, family_id: uuid.UUID, expires_at: datetime
) -> str:
    raw, token_hash = generate_refresh_token()
    session.add(
        RefreshToken(
            user_id=user_id, family_id=family_id, token_hash=token_hash, expires_at=expires_at
        )
    )
    return raw


async def start_session(
    session: AsyncSession, user_id: uuid.UUID, settings: Settings
) -> tuple[str, datetime]:
    expires_at = datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days)
    raw = _add(session, user_id, uuid.uuid4(), expires_at)
    await session.commit()
    return raw, expires_at


async def rotate(session: AsyncSession, raw: str) -> tuple[uuid.UUID, str, datetime]:
    """Consume ``raw`` and return (user_id, next_token, session_expiry)."""
    token_hash = hash_refresh_token(raw)
    now = datetime.now(UTC)
    # One conditional UPDATE, so concurrent requests cannot both consume the token.
    row = (
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.token_hash == token_hash,
                RefreshToken.used_at.is_(None),
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(RefreshToken.user_id, RefreshToken.family_id, RefreshToken.expires_at)
        )
    ).first()
    if row is None:
        await _refuse(session, token_hash, now)
    assert row is not None
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        await session.rollback()
        raise AuthenticationError("Session has ended")
    next_raw = _add(session, row.user_id, row.family_id, row.expires_at)
    await session.commit()
    return row.user_id, next_raw, row.expires_at


async def _refuse(session: AsyncSession, token_hash: str, now: datetime) -> None:
    token = await session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .execution_options(populate_existing=True)
    )
    if token is not None and token.used_at is not None and token.revoked_at is None:
        if now - token.used_at <= REUSE_GRACE:
            raise RefreshConflictError("This session was just refreshed. Try again.")
        logger.warning("refresh token reuse: revoking session of user %s", token.user_id)
        await _revoke_family(session, token.family_id, now)
    raise AuthenticationError("Session has ended")


async def _revoke_family(session: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()


async def end_session(session: AsyncSession, raw: str) -> None:
    family_id = await session.scalar(
        select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_refresh_token(raw))
    )
    if family_id is not None:
        await _revoke_family(session, family_id, datetime.now(UTC))
