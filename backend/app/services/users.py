from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthenticationError, ConflictError
from app.core.security import hash_password, password_needs_rehash, verify_password
from app.models import User
from app.schemas.auth import RegisterRequest


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def register_user(session: AsyncSession, data: RegisterRequest) -> User:
    user = User(
        email=normalize_email(data.email),
        password_hash=hash_password(data.password),
        full_name=data.full_name,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("A user with this email already exists") from exc
    return user


async def authenticate_user(session: AsyncSession, email: str, password: str) -> User:
    """Return the user for valid credentials, else raise one generic AuthenticationError."""
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    valid = verify_password(user.password_hash if user else None, password)
    if not user or not valid or not user.is_active:
        raise AuthenticationError("Incorrect email or password")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        await session.commit()
    return user


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)
