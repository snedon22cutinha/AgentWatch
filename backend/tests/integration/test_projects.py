import uuid

from sqlalchemy import func, select

from app.models import Agent, ApiKey, Project

P = "/api/v1/projects"


async def test_project_crud(client, alice):
    headers, _ = alice
    r = await client.post(P, json={"name": "  Support Bot ", "description": "d"}, headers=headers)
    assert r.status_code == 201
    project = r.json()
    assert project["name"] == "Support Bot" and project["is_demo"] is False

    assert (await client.get(f"{P}/{project['id']}", headers=headers)).json()["id"] == project["id"]

    r = await client.patch(f"{P}/{project['id']}", json={"description": "new"}, headers=headers)
    assert r.status_code == 200 and r.json()["description"] == "new"
    assert r.json()["name"] == "Support Bot"

    r = await client.patch(f"{P}/{project['id']}", json={"name": "Renamed"}, headers=headers)
    assert r.json()["name"] == "Renamed"

    assert (await client.delete(f"{P}/{project['id']}", headers=headers)).status_code == 204
    assert (await client.get(f"{P}/{project['id']}", headers=headers)).status_code == 404


async def test_requires_auth(client):
    assert (await client.get(P)).status_code == 401
    assert (await client.post(P, json={"name": "x"})).status_code == 401


async def test_validation(client, alice):
    headers, _ = alice
    for payload in ({"name": ""}, {"name": "   "}, {"name": "x" * 121}, {}):
        r = await client.post(P, json=payload, headers=headers)
        assert r.status_code == 422, payload
    r = await client.post(P, json={"name": "ok"}, headers=headers)
    r = await client.patch(f"{P}/{r.json()['id']}", json={"name": None}, headers=headers)
    assert r.status_code == 422
    assert (await client.get(f"{P}/not-a-uuid", headers=headers)).status_code == 422


async def test_duplicate_name_conflict_but_allowed_across_users(client, alice, bob):
    ah, _ = alice
    bh, _ = bob
    assert (await client.post(P, json={"name": "Same"}, headers=ah)).status_code == 201
    assert (await client.post(P, json={"name": "Same"}, headers=ah)).status_code == 409
    assert (await client.post(P, json={"name": "Same"}, headers=bh)).status_code == 201
    other = (await client.post(P, json={"name": "Other"}, headers=ah)).json()
    r = await client.patch(f"{P}/{other['id']}", json={"name": "Same"}, headers=ah)
    assert r.status_code == 409


async def test_list_pagination(client, alice):
    headers, _ = alice
    for i in range(5):
        await client.post(P, json={"name": f"p{i}"}, headers=headers)
    r = await client.get(P, params={"limit": 2, "offset": 0}, headers=headers)
    body = r.json()
    assert body["total"] == 5 and len(body["items"]) == 2 and body["limit"] == 2
    r2 = await client.get(P, params={"limit": 2, "offset": 4}, headers=headers)
    assert len(r2.json()["items"]) == 1
    ids = {i["id"] for i in body["items"]} | {i["id"] for i in r2.json()["items"]}
    assert len(ids) == 3
    assert (await client.get(P, params={"limit": 101}, headers=headers)).status_code == 422
    assert (await client.get(P, params={"offset": -1}, headers=headers)).status_code == 422


async def test_empty_list_has_no_fabricated_data(client, alice):
    headers, _ = alice
    body = (await client.get(P, headers=headers)).json()
    assert body == {"items": [], "total": 0, "limit": 50, "offset": 0}


async def test_delete_project_cascades(client, db, alice):
    headers, _ = alice
    pid = (await client.post(P, json={"name": "p"}, headers=headers)).json()["id"]
    await client.post(f"{P}/{pid}/agents", json={"name": "a"}, headers=headers)
    await client.post(f"{P}/{pid}/api-keys", json={"name": "k"}, headers=headers)
    await client.delete(f"{P}/{pid}", headers=headers)
    for model in (Project, Agent, ApiKey):
        assert await db.scalar(select(func.count()).select_from(model)) == 0
    assert (await client.get(f"{P}/{uuid.uuid4()}", headers=headers)).status_code == 404
