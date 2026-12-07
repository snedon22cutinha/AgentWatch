import uuid

P = "/api/v1/projects"


async def _project(client, headers, name="proj"):
    return (await client.post(P, json={"name": name}, headers=headers)).json()["id"]


async def test_agent_lifecycle(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    r = await client.post(
        f"{P}/{pid}/agents",
        json={"name": " researcher ", "framework": "langgraph", "attributes": {"team": "x"}},
        headers=headers,
    )
    assert r.status_code == 201
    agent = r.json()
    assert agent["name"] == "researcher" and agent["project_id"] == pid
    assert agent["is_active"] is True and agent["attributes"] == {"team": "x"}

    r = await client.get(f"{P}/{pid}/agents", headers=headers)
    assert r.json()["total"] == 1

    r = await client.patch(
        f"{P}/{pid}/agents/{agent['id']}",
        json={"is_active": False, "version": "2"},
        headers=headers,
    )
    assert r.status_code == 200 and r.json()["is_active"] is False and r.json()["version"] == "2"

    assert (await client.get(f"{P}/{pid}/agents/{agent['id']}", headers=headers)).status_code == 200
    assert (
        await client.delete(f"{P}/{pid}/agents/{agent['id']}", headers=headers)
    ).status_code == 204
    assert (await client.get(f"{P}/{pid}/agents/{agent['id']}", headers=headers)).status_code == 404


async def test_agent_name_unique_per_project(client, alice):
    headers, _ = alice
    p1, p2 = await _project(client, headers, "p1"), await _project(client, headers, "p2")
    assert (
        await client.post(f"{P}/{p1}/agents", json={"name": "a"}, headers=headers)
    ).status_code == 201
    assert (
        await client.post(f"{P}/{p1}/agents", json={"name": "a"}, headers=headers)
    ).status_code == 409
    assert (
        await client.post(f"{P}/{p2}/agents", json={"name": "a"}, headers=headers)
    ).status_code == 201


async def test_agent_validation(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    for payload in (
        {"name": ""},
        {},
        {"name": "a", "attributes": "nope"},
        {"name": "a", "framework": "x" * 81},
    ):
        assert (
            await client.post(f"{P}/{pid}/agents", json=payload, headers=headers)
        ).status_code == 422
    aid = (await client.post(f"{P}/{pid}/agents", json={"name": "a"}, headers=headers)).json()["id"]
    r = await client.patch(f"{P}/{pid}/agents/{aid}", json={"is_active": None}, headers=headers)
    assert r.status_code == 422


async def test_agent_not_found_cases(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    assert (
        await client.get(f"{P}/{pid}/agents/{uuid.uuid4()}", headers=headers)
    ).status_code == 404
    assert (
        await client.post(f"{P}/{uuid.uuid4()}/agents", json={"name": "a"}, headers=headers)
    ).status_code == 404
    other = await _project(client, headers, "other")
    aid = (await client.post(f"{P}/{pid}/agents", json={"name": "a"}, headers=headers)).json()["id"]
    # An agent can't be reached through a different project's path.
    assert (await client.get(f"{P}/{other}/agents/{aid}", headers=headers)).status_code == 404


async def test_agents_require_auth(client, alice):
    headers, _ = alice
    pid = await _project(client, headers)
    assert (await client.get(f"{P}/{pid}/agents")).status_code == 401
