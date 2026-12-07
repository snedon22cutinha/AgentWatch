import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select

from app.core.security import JWT_ALGORITHM
from app.models import User
from tests.conftest import PASSWORD


async def test_register_success_hides_password(client, db):
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": "New@Example.com", "password": PASSWORD, "full_name": "  Ann  "},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "new@example.com"
    assert body["full_name"] == "Ann"
    assert "password" not in body and "password_hash" not in body
    user = await db.scalar(select(User).where(User.email == "new@example.com"))
    assert user.password_hash.startswith("$argon2")
    assert PASSWORD not in user.password_hash


async def test_register_duplicate_email_is_case_insensitive(client):
    payload = {"email": "dup@example.com", "password": PASSWORD}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    r = await client.post("/api/v1/auth/register", json={**payload, "email": "DUP@example.com"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


async def test_register_validation(client):
    for payload in (
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "a@example.com", "password": "short"},
        {"email": "a@example.com", "password": "x" * 129},
        {"email": "a@example.com"},
    ):
        r = await client.post("/api/v1/auth/register", json=payload)
        assert r.status_code == 422, payload
        assert r.json()["error"]["code"] == "validation_error"


async def test_login_success(client):
    await client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": PASSWORD}
    )
    r = await client.post(
        "/api/v1/auth/login", json={"email": "A@example.com", "password": PASSWORD}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] > 0 and body["access_token"]


async def test_login_failures_are_indistinguishable(client):
    await client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": PASSWORD}
    )
    wrong_pw = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "nope-nope"}
    )
    no_user = await client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "nope-nope"}
    )
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()
    assert wrong_pw.headers["www-authenticate"] == "Bearer"


async def test_inactive_user_cannot_login_or_use_token(client, db, alice):
    headers, user = alice
    await db.execute(
        User.__table__.update().where(User.id == uuid.UUID(user["id"])).values(is_active=False)
    )
    await db.commit()
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    r = await client.post(
        "/api/v1/auth/login", json={"email": "alice@example.com", "password": PASSWORD}
    )
    assert r.status_code == 401


async def test_me_returns_current_user(client, alice):
    headers, user = alice
    r = await client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 200 and r.json()["id"] == user["id"]


async def test_me_requires_valid_token(client, settings, alice):
    _, user = alice
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    bad = {"Authorization": "Bearer garbage"}
    assert (await client.get("/api/v1/auth/me", headers=bad)).status_code == 401
    now = datetime.now(UTC)
    expired = jwt.encode(
        {
            "sub": user["id"],
            "type": "access",
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        },
        settings.secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"]


async def test_token_for_deleted_user_rejected(client, db, alice):
    headers, user = alice
    await db.execute(User.__table__.delete().where(User.id == uuid.UUID(user["id"])))
    await db.commit()
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
