import pytest
import redis.asyncio as aioredis

from app.schemas.health import DependencyCheck


async def _redis_available(url: str) -> bool:
    client = aioredis.Redis.from_url(url, socket_connect_timeout=1)
    try:
        await client.ping()
        return True
    except Exception:
        return False
    finally:
        await client.aclose()


async def test_liveness(client):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_readiness_ok_with_real_database_and_redis(client, settings):
    if not await _redis_available(settings.redis_url):
        pytest.skip("Redis not reachable at TEST_REDIS_URL")
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"


async def test_readiness_503_when_redis_down(client, monkeypatch):
    async def _down(_):
        return DependencyCheck(status="error", detail="redis unreachable")

    monkeypatch.setattr("app.api.v1.routes.health.check_redis", _down)
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["redis"]["status"] == "error"
    assert body["checks"]["database"]["status"] == "ok"


async def test_readiness_503_when_database_down(client, monkeypatch):
    async def _down(_):
        return DependencyCheck(status="error", detail="database unreachable")

    monkeypatch.setattr("app.api.v1.routes.health.check_database", _down)
    assert (await client.get("/api/v1/health/ready")).status_code == 503


async def test_redis_check_skipped_when_unconfigured(settings):
    from app.services.health import check_redis

    cfg = settings.model_copy(update={"redis_url": None})
    assert (await check_redis(cfg)).status == "skipped"


async def test_redis_check_reports_error_on_unreachable_host(settings):
    from app.services.health import check_redis

    cfg = settings.model_copy(update={"redis_url": "redis://127.0.0.1:1/0"})
    result = await check_redis(cfg)
    assert result.status == "error" and "127.0.0.1" not in (result.detail or "")


async def test_unknown_route_uses_error_envelope(client):
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
