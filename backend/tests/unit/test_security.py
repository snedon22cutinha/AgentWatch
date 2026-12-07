import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.security import (
    JWT_ALGORITHM,
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_api_key,
    hash_password,
    verify_password,
)


def test_password_hash_is_argon2_and_verifies():
    h = hash_password("s3cret-password")
    assert h.startswith("$argon2")
    assert "s3cret-password" not in h
    assert verify_password(h, "s3cret-password")
    assert not verify_password(h, "wrong")


def test_password_hashes_are_salted():
    assert hash_password("same-password") != hash_password("same-password")


def test_verify_password_with_no_hash_is_false():
    assert verify_password(None, "anything") is False


def test_verify_password_with_garbage_hash_is_false():
    assert verify_password("not-a-hash", "x") is False


def test_token_roundtrip(settings):
    uid = uuid.uuid4()
    token, expires_in = create_access_token(uid, settings)
    assert expires_in == settings.access_token_expire_minutes * 60
    assert decode_access_token(token, settings) == uid


def test_expired_token_rejected(settings):
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "type": "access",
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        },
        settings.secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(AuthenticationError, match="expired"):
        decode_access_token(token, settings)


def test_token_signed_with_other_key_rejected(settings):
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "iat": now, "exp": now + timedelta(hours=1)},
        "a-completely-different-secret-key-0123456789",
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(token, settings)


def test_unsigned_alg_none_token_rejected(settings):
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "iat": now, "exp": now + timedelta(hours=1)},
        None,
        algorithm="none",
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(token, settings)


def test_wrong_token_type_rejected(settings):
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "refresh", "iat": now, "exp": now + timedelta(hours=1)},
        settings.secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(token, settings)


def test_garbage_token_rejected(settings):
    with pytest.raises(AuthenticationError):
        decode_access_token("not.a.jwt", settings)


def test_api_key_generation():
    raw, prefix, key_hash = generate_api_key()
    assert raw.startswith("aw_") and raw.startswith(prefix)
    assert len(prefix) == 11
    assert key_hash == hash_api_key(raw) and raw not in key_hash
    assert generate_api_key()[0] != raw


def test_short_secret_key_rejected():
    with pytest.raises(ValueError, match="at least 32"):
        Settings(secret_key="short", _env_file=None)  # type: ignore[call-arg]


def test_database_url_built_from_parts_and_normalised():
    s = Settings(
        secret_key="x" * 40,
        postgres_user="u",
        postgres_password="p@ss",
        postgres_host="h",
        postgres_port=5439,
        postgres_db="d",
        database_url=None,
        _env_file=None,
    )  # type: ignore[call-arg]
    assert s.async_database_url.startswith("postgresql+asyncpg://u:p%40ss@h:5439/d")
    s2 = Settings(secret_key="x" * 40, database_url="postgresql://a:b@c/d", _env_file=None)  # type: ignore[call-arg]
    assert s2.async_database_url == "postgresql+asyncpg://a:b@c/d"
