"""SQLAlchemy async engine, session factory, and FastAPI database dependency."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, settings


def create_database_engine(config: Settings = settings) -> AsyncEngine:
    """Build the process-wide async engine using centralized pool settings."""
    return create_async_engine(
        config.database_url,
        echo=config.database_echo,
        pool_pre_ping=True,
        pool_size=config.database_pool_size,
        max_overflow=config.database_max_overflow,
        pool_recycle=config.database_pool_recycle_seconds,
        pool_timeout=config.database_pool_timeout_seconds,
    )


def create_session_factory(
    database_engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Create sessions that do not expire loaded attributes after commit."""
    return async_sessionmaker(
        bind=database_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


engine = create_database_engine()
SessionLocal = create_session_factory(engine)


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield one request-scoped session and roll back failed requests.

    This dependency deliberately does not auto-commit. Business services or
    route handlers must commit explicitly after a successful operation.
    """
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def dispose_database() -> None:
    """Dispose the connection pool during application shutdown."""
    await engine.dispose()
