import uuid

from sqlalchemy import select

from app.models import ApiKey
from app.services.api_keys import authenticate_api_key

P = "/api/v1/projects"


async def _project(client, headers):
    return (await client.post(P, json={"name": "proj"}, headers=headers)).json()["id"]


async def test_create_returns_raw_key_once_and_stores_only_hash(client, db, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    r = await client.post(f"{P}/{pid}/api-keys", json={"name": "prod"}, headers=headers)
    assert r.status_code == 201
    created = r.json()
    raw = created["key"]
    assert raw.startswith("aw_") and created["key_prefix"] == raw[:11]
    assert created["revoked_at"] is None and "key_hash" not in created

    row = await db.scalar(select(ApiKey).where(ApiKey.id == uuid.UUID(created["id"])))
    assert row.key_hash != raw and raw not in row.key_hash and len(row.key_hash) == 64

    listed = (await client.get(f"{P}/{pid}/api-keys", headers=headers)).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert "key" not in item and "key_hash" not in item and item["key_prefix"] == raw[:11]


async def test_keys_are_unique(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    keys = {
        (await client.post(f"{P}/{pid}/api-keys", json={"name": f"k{i}"}, headers=headers)).json()[
            "key"
        ]
        for i in range(3)
    }
    assert len(keys) == 3


async def test_key_authenticates_then_revocation_blocks_it(client, db, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    created = (await client.post(f"{P}/{pid}/api-keys", json={"name": "k"}, headers=headers)).json()
    raw = created["key"]

    key = await authenticate_api_key(db, raw)
    assert key is not None and str(key.project_id) == pid
    assert key.last_used_at is not None
    assert await authenticate_api_key(db, raw + "x") is None
    assert await authenticate_api_key(db, "aw_unknown") is None

    r = await client.post(f"{P}/{pid}/api-keys/{created['id']}/revoke", headers=headers)
    assert r.status_code == 200 and r.json()["revoked_at"] is not None
    assert await authenticate_api_key(db, raw) is None


async def test_revoke_is_idempotent(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    kid = (await client.post(f"{P}/{pid}/api-keys", json={"name": "k"}, headers=headers)).json()[
        "id"
    ]
    first = (await client.post(f"{P}/{pid}/api-keys/{kid}/revoke", headers=headers)).json()
    second = await client.post(f"{P}/{pid}/api-keys/{kid}/revoke", headers=headers)
    assert second.status_code == 200 and second.json()["revoked_at"] == first["revoked_at"]
    listed = (await client.get(f"{P}/{pid}/api-keys", headers=headers)).json()["items"]
    assert listed[0]["revoked_at"] == first["revoked_at"]  # revoked keys stay listed for audit


async def test_validation_and_not_found(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    assert (
        await client.post(f"{P}/{pid}/api-keys", json={"name": ""}, headers=headers)
    ).status_code == 422
    assert (await client.post(f"{P}/{pid}/api-keys", json={}, headers=headers)).status_code == 422
    r = await client.post(f"{P}/{pid}/api-keys/{uuid.uuid4()}/revoke", headers=headers)
    assert r.status_code == 404
    assert (
        await client.post(f"{P}/{uuid.uuid4()}/api-keys", json={"name": "k"}, headers=headers)
    ).status_code == 404


async def test_requires_auth(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    assert (await client.post(f"{P}/{pid}/api-keys", json={"name": "k"})).status_code == 401
    assert (await client.get(f"{P}/{pid}/api-keys")).status_code == 401
