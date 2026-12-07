"""Phase 10: sessions, project membership, rate and size limits, CORS, data retention."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from pydantic import ValidationError
from redis import Redis
from sqlalchemy import func, select, text

from app.core.config import Settings, get_settings
from app.db.sync_session import get_sync_session_factory, reset_sync_engine
from app.models import ErrorRecord, Evaluation, RefreshToken, Span, Trace
from app.services import retention
from tests.conftest import PASSWORD, TEST_REDIS_URL

API = "/api/v1"
COOKIE = "aw_refresh"


async def login(client, email="alice@example.com"):
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r


async def refresh(client, token, **headers):
    client.cookies.clear()
    return await client.post(
        f"{API}/auth/refresh", headers={"Cookie": f"{COOKIE}={token}", **headers}
    )


# -- sessions ---------------------------------------------------------------------------------


async def test_login_sets_a_locked_down_refresh_cookie(client, alice, db):
    r = await login(client)
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=strict" in header and "path=/api/v1/auth" in header
    assert "secure" not in header  # only in production (or when configured)
    assert "refresh" not in r.json() and set(r.json()) == {
        "access_token",
        "token_type",
        "expires_in",
    }
    stored = (await db.scalars(select(RefreshToken.token_hash))).all()
    assert r.cookies[COOKIE] not in stored  # only hashes are kept


def test_cookie_is_secure_in_production():
    base = {"secret_key": "x" * 40, "_env_file": None}
    assert Settings(environment="production", **base).cookie_secure
    assert not Settings(environment="production", refresh_cookie_secure=False, **base).cookie_secure


async def test_refresh_rotates_and_the_new_access_token_works(client, alice):
    first = (await login(client)).cookies[COOKIE]
    r = await refresh(client, first)
    assert r.status_code == 200, r.text
    second = r.cookies[COOKIE]
    assert second != first
    me = await client.get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    )
    assert me.json()["email"] == "alice@example.com"
    assert (await refresh(client, second)).status_code == 200


async def test_immediate_reuse_is_refused_without_ending_the_session(client, alice):
    first = (await login(client)).cookies[COOKIE]
    second = (await refresh(client, first)).cookies[COOKIE]
    r = await refresh(client, first)
    assert r.status_code == 409 and r.json()["error"]["code"] == "refresh_conflict"
    assert (await refresh(client, second)).status_code == 200


async def test_later_reuse_revokes_the_whole_session(client, alice, db):
    first = (await login(client)).cookies[COOKIE]
    second = (await refresh(client, first)).cookies[COOKIE]
    await db.execute(text("UPDATE refresh_tokens SET used_at = used_at - interval '1 minute'"))
    await db.commit()
    assert (await refresh(client, first)).status_code == 401  # stolen token replayed
    assert (await refresh(client, second)).status_code == 401  # and the real one is dead too


async def test_logout_ends_the_session(client, alice):
    token = (await login(client)).cookies[COOKIE]
    client.cookies.clear()
    r = await client.post(f"{API}/auth/logout", headers={"Cookie": f"{COOKIE}={token}"})
    assert r.status_code == 204 and 'aw_refresh=""' in r.headers["set-cookie"]
    assert (await refresh(client, token)).status_code == 401
    assert (await client.post(f"{API}/auth/logout")).status_code == 204  # idempotent


async def test_refresh_rejects_missing_unknown_expired_and_inactive(client, alice, db):
    client.cookies.clear()
    assert (await client.post(f"{API}/auth/refresh")).status_code == 401
    assert (await refresh(client, "nonsense")).status_code == 401
    expired = (await login(client)).cookies[COOKIE]
    await db.execute(text("UPDATE refresh_tokens SET expires_at = now() - interval '1 second'"))
    await db.commit()
    assert (await refresh(client, expired)).status_code == 401
    token = (await login(client)).cookies[COOKIE]
    await db.execute(text("UPDATE users SET is_active = false"))
    await db.commit()
    assert (await refresh(client, token)).status_code == 401


async def test_rotation_does_not_extend_the_session(client, alice, db):
    token = (await login(client)).cookies[COOKIE]
    await refresh(client, token)
    families = (
        await db.execute(
            select(func.count(func.distinct(RefreshToken.expires_at))).group_by(
                RefreshToken.family_id
            )
        )
    ).all()
    assert all(n == 1 for (n,) in families)


async def test_cookie_routes_refuse_foreign_origins(client, alice):
    token = (await login(client)).cookies[COOKIE]
    r = await refresh(client, token, Origin="https://evil.example")
    assert r.status_code == 403
    client.cookies.clear()
    r = await client.post(
        f"{API}/auth/logout",
        headers={"Cookie": f"{COOKIE}={token}", "Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert (await refresh(client, token, Origin="http://localhost:5173")).status_code == 200


# -- membership -------------------------------------------------------------------------------


@pytest_asyncio.fixture
async def shared(client, make_user):
    """Alice owns a project with one trace; Bob is its viewer; Carol is unrelated."""
    alice_h, _ = await make_user("alice@example.com")
    bob_h, bob = await make_user("bob@example.com")
    carol_h, _ = await make_user("carol@example.com")
    pid = (await client.post(f"{API}/projects", json={"name": "p"}, headers=alice_h)).json()["id"]
    key = (
        await client.post(f"{API}/projects/{pid}/api-keys", json={"name": "k"}, headers=alice_h)
    ).json()["key"]
    now = datetime.now(UTC).isoformat()
    r = await client.post(
        f"{API}/ingest/batch",
        headers={"X-AgentWatch-Key": key},
        json={
            "traces": [{"trace_id": "t1", "name": "t", "status": "success", "started_at": now}],
            "spans": [
                {
                    "span_id": "s1",
                    "trace_id": "t1",
                    "name": "llm",
                    "kind": "llm",
                    "status": "ok",
                    "started_at": now,
                }
            ],
        },
    )
    assert r.status_code == 202, r.text
    r = await client.post(
        f"{API}/projects/{pid}/members", json={"email": "Bob@Example.com"}, headers=alice_h
    )
    assert r.status_code == 201, r.text
    trace_id = (await client.get(f"{API}/projects/{pid}/traces", headers=alice_h)).json()["items"][
        0
    ]["id"]
    span_id = (await client.get(f"{API}/traces/{trace_id}", headers=alice_h)).json()["spans"][0][
        "id"
    ]
    return {
        "pid": pid,
        "trace": trace_id,
        "span": span_id,
        "owner": alice_h,
        "viewer": bob_h,
        "stranger": carol_h,
        "bob_id": bob["id"],
    }


READS = [
    "/projects/{pid}",
    "/projects/{pid}/traces",
    "/projects/{pid}/spans",
    "/projects/{pid}/errors",
    "/projects/{pid}/agents",
    "/projects/{pid}/pricing",
    "/projects/{pid}/analytics/summary",
    "/projects/{pid}/analytics/timeseries?metric=traces",
    "/projects/{pid}/analytics/breakdown?by=model",
    "/projects/{pid}/analytics/quality",
    "/projects/{pid}/analytics/quality/low-scores",
    "/projects/{pid}/metrics/summary",
    "/projects/{pid}/metrics/latency",
    "/projects/{pid}/metrics/slowest",
    "/projects/{pid}/metrics/cost/by-model",
    "/projects/{pid}/metrics/cost/by-agent",
    "/traces/{trace}",
    "/spans/{span}/evaluations",
]


@pytest.mark.parametrize("path", READS)
async def test_viewer_can_read_and_stranger_cannot(client, shared, path):
    url = API + path.format(**shared)
    assert (await client.get(url, headers=shared["viewer"])).status_code == 200
    assert (await client.get(url, headers=shared["stranger"])).status_code == 404
    assert (await client.get(url)).status_code == 401


WRITES = [
    ("patch", "/projects/{pid}", {"name": "x"}),
    ("patch", "/projects/{pid}", {"retention_days": 1}),
    ("delete", "/projects/{pid}", None),
    ("get", "/projects/{pid}/api-keys", None),
    ("post", "/projects/{pid}/api-keys", {"name": "x"}),
    ("post", "/projects/{pid}/agents", {"name": "x"}),
    (
        "post",
        "/projects/{pid}/pricing",
        {"provider": "p", "model": "m", "input_price_per_mtok": 1, "output_price_per_mtok": 1},
    ),
    ("post", "/projects/{pid}/pricing/recalculate", None),
    ("get", "/projects/{pid}/members", None),
    ("post", "/projects/{pid}/members", {"email": "carol@example.com"}),
]


@pytest.mark.parametrize("method,path,body", WRITES)
async def test_only_the_owner_can_change_a_project(client, shared, method, path, body):
    url = API + path.format(**shared)
    kwargs = {} if body is None else {"json": body}
    viewer = await client.request(method, url, headers=shared["viewer"], **kwargs)
    assert viewer.status_code == 403, viewer.text
    stranger = await client.request(method, url, headers=shared["stranger"], **kwargs)
    assert stranger.status_code == 404, stranger.text


async def test_roles_are_reported_and_listing_includes_shared_projects(client, shared):
    for who, role in (("owner", "owner"), ("viewer", "viewer")):
        items = (await client.get(f"{API}/projects", headers=shared[who])).json()["items"]
        assert [(p["id"], p["role"]) for p in items] == [(shared["pid"], role)]
    assert (await client.get(f"{API}/projects", headers=shared["stranger"])).json()["total"] == 0


async def test_member_management(client, shared):
    url = f"{API}/projects/{shared['pid']}/members"
    owner = shared["owner"]
    assert [m["email"] for m in (await client.get(url, headers=owner)).json()] == [
        "bob@example.com"
    ]
    for email, status in (
        ("bob@example.com", 409),
        ("alice@example.com", 409),
        ("nobody@example.com", 404),
    ):
        r = await client.post(url, json={"email": email}, headers=owner)
        assert r.status_code == status, r.text
    # A viewer can leave; afterwards the project is invisible to them.
    r = await client.delete(f"{url}/{shared['bob_id']}", headers=shared["viewer"])
    assert r.status_code == 204
    r = await client.get(f"{API}/projects/{shared['pid']}", headers=shared["viewer"])
    assert r.status_code == 404
    assert (await client.delete(f"{url}/{shared['bob_id']}", headers=owner)).status_code == 404


async def test_every_route_except_the_public_ones_requires_authentication(client):
    """Guards against a future endpoint being added without auth."""
    from app.main import app

    public = {
        ("post", "/api/v1/auth/register"),
        ("post", "/api/v1/auth/login"),
        ("post", "/api/v1/auth/logout"),  # cookie-based; a no-op without one
        ("get", "/api/v1/health"),
        ("get", "/api/v1/health/live"),
        ("get", "/api/v1/health/ready"),
    }
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        url = path
        while "{" in url:
            start, end = url.index("{"), url.index("}")
            url = url[:start] + str(uuid.uuid4()) + url[end + 1 :]
        for method in operations:
            if (method, path) in public:
                continue
            r = await client.request(method, url)
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
            checked += 1
    assert checked > 30


# -- rate limits ------------------------------------------------------------------------------


@pytest.fixture
def limits(monkeypatch):
    """Turn rate limits on for one test, starting from empty counters."""
    Redis.from_url(TEST_REDIS_URL).flushdb()

    def _set(**values):
        for name, value in values.items():
            monkeypatch.setattr(get_settings(), name, value)

    return _set


async def test_login_is_rate_limited(client, alice, limits):
    limits(auth_rate_limit_per_minute=3)
    body = {"email": "alice@example.com", "password": "wrong-password"}
    codes = [(await client.post(f"{API}/auth/login", json=body)).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]
    r = await client.post(f"{API}/auth/login", json={**body, "password": PASSWORD})
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60


async def test_ingest_is_rate_limited_per_project(client, alice, limits):
    limits(ingest_rate_limit_per_minute=2)
    headers = alice[0]
    keys = []
    for name in ("a", "b"):
        pid = (await client.post(f"{API}/projects", json={"name": name}, headers=headers)).json()
        keys.append(
            [
                (
                    await client.post(
                        f"{API}/projects/{pid['id']}/api-keys",
                        json={"name": n},
                        headers=headers,
                    )
                ).json()["key"]
                for n in ("one", "two")
            ]
        )

    async def send(key):
        return await client.post(f"{API}/ingest/batch", json={}, headers={"X-AgentWatch-Key": key})

    (a1, a2), (b1, _) = keys
    assert [(await send(k)).status_code for k in (a1, a1)] == [202, 202]
    assert (await send(a2)).status_code == 429  # a second key does not buy more
    assert (await send(b1)).status_code == 202  # other projects are unaffected


async def test_rate_limiter_fails_open_without_redis(client, alice, limits):
    limits(auth_rate_limit_per_minute=1, redis_url="redis://localhost:1/0")
    for _ in range(3):
        await login(client)


# -- size limits, headers, CORS ---------------------------------------------------------------


async def test_oversized_bodies_are_refused(client):
    big = b"x" * (get_settings().max_request_bytes + 1)
    r = await client.post(f"{API}/auth/login", content=big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"

    async def chunks():
        for _ in range(5):
            yield b"x" * 100_000

    r = await client.post(f"{API}/auth/login", content=chunks())  # no Content-Length
    assert r.status_code == 413


async def test_security_headers_and_request_id(client):
    r = await client.get(f"{API}/health", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-request-id"] == "abc-123"
    r = await client.get(f"{API}/health", headers={"X-Request-ID": "<script>" * 50})
    assert "<" not in r.headers["x-request-id"] and len(r.headers["x-request-id"]) == 32


async def test_cors_allows_only_listed_origins(client):
    ask = {"Access-Control-Request-Method": "POST"}
    ok = await client.options(
        f"{API}/auth/refresh", headers={"Origin": "http://localhost:5173", **ask}
    )
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    bad = await client.options(
        f"{API}/auth/refresh", headers={"Origin": "https://evil.example", **ask}
    )
    assert "access-control-allow-origin" not in bad.headers


@pytest.mark.parametrize("origins", ["*", "http://a.test,*", "https://a.test/", "a.test"])
def test_cors_wildcards_and_non_origins_are_refused(origins):
    with pytest.raises(ValidationError):
        Settings(secret_key="x" * 40, cors_origins=origins, _env_file=None)


# -- retention --------------------------------------------------------------------------------


async def _seed(client, db, headers, name, retention_days, ages):
    pid = (await client.post(f"{API}/projects", json={"name": name}, headers=headers)).json()["id"]
    if retention_days:
        r = await client.patch(
            f"{API}/projects/{pid}", json={"retention_days": retention_days}, headers=headers
        )
        assert r.json()["retention_days"] == retention_days
    p = uuid.UUID(pid)
    for age in ages:
        when = datetime.now(UTC) - timedelta(days=age)
        trace = Trace(
            project_id=p,
            external_trace_id=uuid.uuid4().hex,
            name=f"{age}d",
            status="success",
            started_at=when,
        )
        db.add(trace)
        await db.flush()
        span = Span(
            trace_id=trace.id,
            project_id=p,
            external_span_id=uuid.uuid4().hex,
            name="s",
            kind="llm",
            status="ok",
            started_at=when,
        )
        db.add(span)
        await db.flush()
        db.add(
            Evaluation(
                project_id=p,
                trace_id=trace.id,
                span_id=span.id,
                dimension="clarity",
                score=1.0,
                evaluator="t",
                evaluator_version="1",
                status="completed",
            )
        )
        for trace_id in (trace.id, None):
            db.add(
                ErrorRecord(
                    project_id=p,
                    trace_id=trace_id,
                    error_type="E",
                    fingerprint="f",
                    occurred_at=when,
                )
            )
    await db.commit()
    return p


async def _counts(db, project_id):
    return [
        await db.scalar(select(func.count()).select_from(m).where(m.project_id == project_id))
        for m in (Trace, Span, Evaluation, ErrorRecord)
    ]


async def test_retention_deletes_only_expired_data(client, alice, db):
    short = await _seed(client, db, alice[0], "short", 7, [1, 8, 30, 40])
    keep = await _seed(client, db, alice[0], "forever", None, [400])
    reset_sync_engine()
    factory = get_sync_session_factory()
    assert retention.apply_retention(factory, batch_size=2) == 3
    assert await _counts(db, short) == [1, 1, 1, 2]
    assert await _counts(db, keep) == [1, 1, 1, 2]
    assert retention.apply_retention(factory) == 0


async def test_retention_can_be_turned_off_and_is_validated(client, alice, db):
    headers = alice[0]
    pid = await _seed(client, db, headers, "p", 7, [30])
    url = f"{API}/projects/{pid}"
    for bad in (0, -1, 3651, "7", 1.5):
        r = await client.patch(url, json={"retention_days": bad}, headers=headers)
        assert r.status_code == 422, bad
    r = await client.patch(url, json={"retention_days": None}, headers=headers)
    assert r.json()["retention_days"] is None
    reset_sync_engine()
    assert retention.apply_retention(get_sync_session_factory()) == 0
    assert (await _counts(db, pid))[0] == 1


async def test_expired_sessions_are_purged_by_the_task(client, alice, db):
    from app.workers import tasks

    await login(client)
    await db.execute(
        text(
            "UPDATE refresh_tokens SET expires_at = now() - interval '1 day' WHERE id IN "
            "(SELECT id FROM refresh_tokens LIMIT 1)"
        )
    )
    await db.commit()
    reset_sync_engine()
    tasks.apply_retention()
    assert await db.scalar(select(func.count()).select_from(RefreshToken)) == 1


def test_retention_is_scheduled():
    from app.workers.celery_app import celery_app

    assert "agentwatch.apply_retention" in {
        entry["task"] for entry in celery_app.conf.beat_schedule.values()
    }


# -- hostile ingest payloads (security review regressions) ------------------------------------


async def _ingest_key(client, headers) -> tuple[str, dict[str, str]]:
    r = await client.post(f"{API}/projects", json={"name": "p"}, headers=headers)
    pid = r.json()["id"]
    r = await client.post(f"{API}/projects/{pid}/api-keys", json={"name": "k"}, headers=headers)
    return pid, {"X-AgentWatch-Key": r.json()["key"]}


def _span(span_id: str, **extra):
    return {
        "span_id": span_id,
        "trace_id": "t1",
        "name": "call",
        "kind": "llm",
        "status": "ok",
        "started_at": datetime.now(UTC).isoformat(),
        **extra,
    }


async def test_absurdly_nested_body_is_a_400_not_a_crash(client, alice):
    _, key = await _ingest_key(client, alice[0])
    body = b"[" * 200_000 + b"]" * 200_000
    r = await client.post(f"{API}/ingest/batch", content=body, headers=key)
    assert r.status_code == 400, r.text


@pytest.mark.parametrize("field", ["attributes", "usage_raw"])
async def test_deeply_nested_object_rejects_only_that_item(client, alice, field):
    _, key = await _ingest_key(client, alice[0])
    deep: list = []
    for _ in range(100):
        deep = [deep]
    spans = [_span("bad", **{field: {"a": deep}}), _span("good", **{field: {"a": [[1]]}})]
    r = await client.post(f"{API}/ingest/batch", json={"spans": spans}, headers=key)
    assert r.status_code == 202, r.text
    assert r.json()["accepted_spans"] == 1 and r.json()["rejected_count"] == 1
    assert "levels deep" in r.json()["rejected"][0]["reason"]


async def test_token_totals_beyond_32_bits_are_stored_and_readable(client, alice, db):
    pid, key = await _ingest_key(client, alice[0])
    big = 2_000_000_000
    spans = [_span(f"s{i}", input_tokens=big, output_tokens=big) for i in range(3)]
    r = await client.post(f"{API}/ingest/batch", json={"spans": spans}, headers=key)
    assert r.status_code == 202, r.text
    assert (await db.scalar(select(Trace.total_input_tokens))) == 3 * big
    for path in (
        "metrics/summary",
        "analytics/summary",
        "analytics/breakdown?by=model",
        "analytics/breakdown?by=status",
        "analytics/breakdown?by=span_name",
        "analytics/timeseries?metric=tokens",
    ):
        r = await client.get(f"{API}/projects/{pid}/{path}", headers=alice[0])
        assert r.status_code == 200, f"{path}: {r.text}"
    r = await client.get(f"{API}/projects/{pid}/metrics/summary", headers=alice[0])
    assert r.json()["tokens"]["total_tokens"] == 6 * big


def test_database_errors_do_not_carry_statement_parameters():
    reset_sync_engine()
    try:
        with get_sync_session_factory()() as session, pytest.raises(Exception) as caught:
            session.execute(text("SELECT CAST(:v AS integer)"), {"v": "SECRET-PROMPT"})
        statement_and_params = str(caught.value).split("[SQL:", 1)[1]
        assert "SECRET-PROMPT" not in statement_and_params
    finally:
        reset_sync_engine()


# -- demo labelling and Compose configuration (Phase 11) --------------------------------------


async def test_a_project_can_be_labelled_demo_only_at_creation(client, alice):
    headers = alice[0]
    plain = await client.post(f"{API}/projects", json={"name": "real"}, headers=headers)
    demo = await client.post(
        f"{API}/projects", json={"name": "[DEMO] x", "is_demo": True}, headers=headers
    )
    assert plain.json()["is_demo"] is False and demo.json()["is_demo"] is True
    patched = await client.patch(
        f"{API}/projects/{plain.json()['id']}", json={"is_demo": True}, headers=headers
    )
    assert patched.json()["is_demo"] is False


def test_blank_cookie_setting_means_unset():
    base = {"secret_key": "x" * 40, "_env_file": None}
    assert Settings(environment="production", refresh_cookie_secure="", **base).cookie_secure
