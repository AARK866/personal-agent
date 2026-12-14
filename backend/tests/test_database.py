import pytest

from app.core import database
from app.core.config import Settings


def test_create_database_engine_uses_configured_pool(monkeypatch):
    captured = {}
    sentinel = object()

    def fake_create_async_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return sentinel

    monkeypatch.setattr(database, "create_async_engine", fake_create_async_engine)
    config = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://user:password@localhost:5432/test_db",
        database_echo=True,
        database_pool_size=5,
        database_max_overflow=8,
        database_pool_recycle_seconds=900,
        database_pool_timeout_seconds=15,
    )

    result = database.create_database_engine(config)

    assert result is sentinel
    assert captured["url"] == config.database_url
    assert captured["kwargs"] == {
        "echo": True,
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 8,
        "pool_recycle": 900,
        "pool_timeout": 15,
    }


class FakeSession:
    def __init__(self):
        self.rollback_called = False
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        self.closed = True
        return False

    async def rollback(self):
        self.rollback_called = True


@pytest.mark.asyncio
async def test_get_db_closes_session_after_normal_request(monkeypatch):
    fake_session = FakeSession()
    monkeypatch.setattr(database, "SessionLocal", lambda: fake_session)

    generator = database.get_db()
    yielded_session = await anext(generator)
    await generator.aclose()

    assert yielded_session is fake_session
    assert fake_session.closed is True
    assert fake_session.rollback_called is False


@pytest.mark.asyncio
async def test_get_db_rolls_back_and_closes_session_after_error(monkeypatch):
    fake_session = FakeSession()
    monkeypatch.setattr(database, "SessionLocal", lambda: fake_session)

    generator = database.get_db()
    yielded_session = await anext(generator)
    assert yielded_session is fake_session

    with pytest.raises(RuntimeError, match="request failed"):
        await generator.athrow(RuntimeError("request failed"))

    assert fake_session.rollback_called is True
    assert fake_session.closed is True


def test_session_factory_uses_async_session_without_expiring_after_commit():
    from sqlalchemy.ext.asyncio import AsyncSession

    factory = database.create_session_factory(object())

    assert factory.class_ is AsyncSession
    assert factory.kw["expire_on_commit"] is False


@pytest.mark.asyncio
async def test_dispose_database_releases_engine_pool(monkeypatch):
    class FakeEngine:
        disposed = False

        async def dispose(self):
            self.disposed = True

    fake_engine = FakeEngine()
    monkeypatch.setattr(database, "engine", fake_engine)

    await database.dispose_database()

    assert fake_engine.disposed is True
