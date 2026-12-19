"""Tenant and user persistence; transaction ownership stays with the caller."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import Tenant, User


async def get_tenant_by_code(db: AsyncSession, tenant_code: str) -> Tenant | None:
    return await db.scalar(select(Tenant).where(Tenant.tenant_code == tenant_code))


async def get_tenant_by_id(db: AsyncSession, tenant_id: int) -> Tenant | None:
    return await db.scalar(select(Tenant).where(Tenant.id == tenant_id))


async def get_user_by_username(
    db: AsyncSession, tenant_id: int, username: str
) -> User | None:
    return await db.scalar(
        select(User).where(User.tenant_id == tenant_id, User.username == username)
    )


async def get_user_by_id(
    db: AsyncSession, tenant_id: int, user_id: int
) -> User | None:
    return await db.scalar(
        select(User).where(User.tenant_id == tenant_id, User.id == user_id)
    )


async def list_users(
    db: AsyncSession, tenant_id: int, *, offset: int = 0, limit: int = 50
) -> list[User]:
    """Return a deterministic page of users within one tenant."""
    rows = await db.scalars(
        select(User)
        .where(User.tenant_id == tenant_id)
        .order_by(User.id)
        .offset(offset)
        .limit(limit)
    )
    return list(rows.all())


def add_tenant(db: AsyncSession, tenant: Tenant) -> None:
    db.add(tenant)


def add_user(db: AsyncSession, user: User) -> None:
    db.add(user)
