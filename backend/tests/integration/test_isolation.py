"""A user must never see or change another user's projects, agents or API keys."""

import uuid

from sqlalchemy import select

from app.models import Agent, ApiKey, Project
from app.services.api_keys import authenticate_api_key

P = "/api/v1/projects"


async def _setup(client, alice):
    ah, _ = alice
    pid = (await client.post(P, json={"name": "alice-proj"}, headers=ah)).json()["id"]
    aid = (await client.post(f"{P}/{pid}/agents", json={"name": "agent"}, headers=ah)).json()["id"]
    key = (await client.post(f"{P}/{pid}/api-keys", json={"name": "key"}, headers=ah)).json()
    return pid, aid, key


async def test_other_user_gets_404_not_403(client, alice, bob):
    bh, _ = bob
    pid, aid, key = await _setup(client, alice)
    missing = await client.get(f"{P}/{uuid.uuid4()}", headers=bh)
    foreign = await client.get(f"{P}/{pid}", headers=bh)
    assert foreign.status_code == 404
    assert foreign.json() == missing.json()  # indistinguishable from a nonexistent project

    requests = [
        ("PATCH", f"{P}/{pid}", {"name": "hijacked"}),
        ("DELETE", f"{P}/{pid}", None),
        ("GET", f"{P}/{pid}/agents", None),
        ("POST", f"{P}/{pid}/agents", {"name": "evil"}),
        ("GET", f"{P}/{pid}/agents/{aid}", None),
        ("PATCH", f"{P}/{pid}/agents/{aid}", {"name": "evil"}),
        ("DELETE", f"{P}/{pid}/agents/{aid}", None),
        ("GET", f"{P}/{pid}/api-keys", None),
        ("POST", f"{P}/{pid}/api-keys", {"name": "evil"}),
        ("POST", f"{P}/{pid}/api-keys/{key['id']}/revoke", None),
    ]
    for method, url, body in requests:
        r = await client.request(method, url, json=body, headers=bh)
        assert r.status_code == 404, (method, url, r.status_code)


async def test_foreign_attempts_change_nothing(client, db, alice, bob):
    bh, _ = bob
    pid, aid, key = await _setup(client, alice)
    await client.patch(f"{P}/{pid}", json={"name": "hijacked"}, headers=bh)
    await client.delete(f"{P}/{pid}", headers=bh)
    await client.delete(f"{P}/{pid}/agents/{aid}", headers=bh)
    await client.post(f"{P}/{pid}/api-keys/{key['id']}/revoke", headers=bh)
    await client.post(f"{P}/{pid}/agents", json={"name": "evil"}, headers=bh)
    await client.post(f"{P}/{pid}/api-keys", json={"name": "evil"}, headers=bh)

    project = await db.scalar(select(Project).where(Project.id == uuid.UUID(pid)))
    assert project is not None and project.name == "alice-proj"
    assert len((await db.scalars(select(Agent))).all()) == 1
    keys = (await db.scalars(select(ApiKey))).all()
    assert len(keys) == 1 and keys[0].revoked_at is None
    assert await authenticate_api_key(db, key["key"]) is not None


async def test_lists_only_show_own_data(client, alice, bob):
    ah, _ = alice
    bh, _ = bob
    await _setup(client, alice)
    assert (await client.get(P, headers=bh)).json()["total"] == 0
    bpid = (await client.post(P, json={"name": "bob-proj"}, headers=bh)).json()["id"]
    assert (await client.get(P, headers=ah)).json()["total"] == 1
    assert (await client.get(f"{P}/{bpid}/agents", headers=bh)).json()["total"] == 0
    assert (await client.get(f"{P}/{bpid}/api-keys", headers=bh)).json()["total"] == 0


async def test_cannot_reach_foreign_children_via_own_project(client, alice, bob):
    bh, _ = bob
    _, aid, key = await _setup(client, alice)
    bpid = (await client.post(P, json={"name": "bob-proj"}, headers=bh)).json()["id"]
    assert (await client.get(f"{P}/{bpid}/agents/{aid}", headers=bh)).status_code == 404
    assert (await client.delete(f"{P}/{bpid}/agents/{aid}", headers=bh)).status_code == 404
    assert (
        await client.post(f"{P}/{bpid}/api-keys/{key['id']}/revoke", headers=bh)
    ).status_code == 404


async def test_token_of_one_user_never_acts_as_another(client, alice, bob):
    ah, auser = alice
    bh, buser = bob
    assert (await client.get("/api/v1/auth/me", headers=ah)).json()["id"] == auser["id"]
    assert (await client.get("/api/v1/auth/me", headers=bh)).json()["id"] == buser["id"]
