"""Password hashing, JWT handling and API key generation/hashing."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import Settings
from app.core.errors import AuthenticationError

JWT_ALGORITHM = "HS256"
API_KEY_PREFIX = "aw_"
API_KEY_DISPLAY_PREFIX_LEN = len(API_KEY_PREFIX) + 8

_hasher = PasswordHasher()
# Used to keep login timing similar whether or not the email exists.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Verify a password. With password_hash=None, burns equal time and returns False."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def create_access_token(user_id: uuid.UUID, settings: Settings) -> tuple[str, int]:
    """Return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires = timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": now,
        "exp": now + expires,
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=JWT_ALGORITHM)
    return token, int(expires.total_seconds())


def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub", "iat"]},
        )
        if payload.get("type") != "access":
            raise AuthenticationError("Invalid token type")
        return uuid.UUID(payload["sub"])
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired") from exc
    except (jwt.PyJWTError, ValueError) as exc:
        raise AuthenticationError("Invalid token") from exc


def generate_refresh_token() -> tuple[str, str]:
    """Return (raw_token, token_hash)."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh_token(raw)


def hash_refresh_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()  # 384 random bits: no salt needed


def generate_api_key() -> tuple[str, str, str]:
    """Return (raw_key, display_prefix, key_hash). The raw key is shown to the user only once."""
    raw = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, raw[:API_KEY_DISPLAY_PREFIX_LEN], hash_api_key(raw)


def hash_api_key(raw_key: str) -> str:
    # API keys are 256-bit random values, so a fast unsalted hash is appropriate (and lets
    # us look keys up by hash).
    return hashlib.sha256(raw_key.encode()).hexdigest()
