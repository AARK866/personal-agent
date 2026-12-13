import pytest
from fastapi import HTTPException

from app.api.routes import health as health_route


class FakeConnection:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def execute(self, statement):
        return None


class FakeEngine:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail

    def connect(self):
        if self.should_fail:
            raise RuntimeError("database unavailable")
        return FakeConnection()


class FakeRedisClient:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail
        self.closed = False

    async def ping(self):
        if self.should_fail:
            raise RuntimeError("redis unavailable")
        return True

    async def aclose(self):
        self.closed = True


class FakeRedis:
    client = None

    @classmethod
    def from_url(cls, url):
        return cls.client


@pytest.mark.asyncio
async def test_health_returns_healthy_when_dependencies_are_available(monkeypatch):
    redis_client = FakeRedisClient()
    FakeRedis.client = redis_client
    monkeypatch.setattr(health_route, "engine", FakeEngine())
    monkeypatch.setattr(health_route, "Redis", FakeRedis)

    result = await health_route.health()

    assert result == {
        "status": "healthy",
        "checks": {"database": "ok", "redis": "ok"},
    }
    assert redis_client.closed is True


@pytest.mark.asyncio
async def test_health_reports_database_failure(monkeypatch):
    redis_client = FakeRedisClient()
    FakeRedis.client = redis_client
    monkeypatch.setattr(health_route, "engine", FakeEngine(should_fail=True))
    monkeypatch.setattr(health_route, "Redis", FakeRedis)

    result = await health_route.health()

    assert result["status"] == "degraded"
    assert result["checks"] == {"database": "error", "redis": "ok"}
    assert redis_client.closed is True


@pytest.mark.asyncio
async def test_health_reports_redis_failure_and_still_closes_client(monkeypatch):
    redis_client = FakeRedisClient(should_fail=True)
    FakeRedis.client = redis_client
    monkeypatch.setattr(health_route, "engine", FakeEngine())
    monkeypatch.setattr(health_route, "Redis", FakeRedis)

    result = await health_route.health()

    assert result["status"] == "degraded"
    assert result["checks"] == {"database": "ok", "redis": "error"}
    assert redis_client.closed is True


@pytest.mark.asyncio
async def test_ready_returns_result_when_dependencies_are_healthy(monkeypatch):
    expected = {"status": "healthy", "checks": {"database": "ok", "redis": "ok"}}

    async def fake_health():
        return expected

    monkeypatch.setattr(health_route, "health", fake_health)

    assert await health_route.ready() == expected


@pytest.mark.asyncio
async def test_ready_returns_503_when_dependency_is_unavailable(monkeypatch):
    degraded = {"status": "degraded", "checks": {"database": "error", "redis": "ok"}}

    async def fake_health():
        return degraded

    monkeypatch.setattr(health_route, "health", fake_health)

    with pytest.raises(HTTPException) as exc_info:
        await health_route.ready()

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == degraded
