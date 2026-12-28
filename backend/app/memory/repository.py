"""Scoped queries for the existing memories and memory_versions tables."""

from sqlalchemy import select

from app.models.memory import Memory, MemoryVersion


class MemoryRepository:
    @staticmethod
    def owned_query(tenant_id, user_id):
        return select(Memory).where(
            Memory.tenant_id == tenant_id,
            Memory.user_id == user_id,
        )

    @classmethod
    def active_query(cls, tenant_id, user_id):
        return cls.owned_query(tenant_id, user_id).where(Memory.status == "active")

    @classmethod
    async def get_active(cls, db, tenant_id, user_id, memory_id, *, lock=False):
        stmt = cls.active_query(tenant_id, user_id).where(Memory.id == memory_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return await db.scalar(stmt)

    @classmethod
    async def get_for_forget(cls, db, tenant_id, user_id, memory_id):
        # Preserve idempotent DELETE for an already-deleted owned memory.
        stmt = cls.owned_query(tenant_id, user_id).where(
            Memory.id == memory_id, Memory.status.in_(("active", "deleted"))
        ).with_for_update().execution_options(populate_existing=True)
        return await db.scalar(stmt)

    @classmethod
    async def list_active(cls, db, tenant_id, user_id, *, limit=100, memory_type=None):
        stmt = cls.active_query(tenant_id, user_id)
        if memory_type is not None:
            stmt = stmt.where(Memory.memory_type == memory_type)
        result = await db.scalars(stmt.order_by(
            Memory.importance.desc(), Memory.created_at.desc(), Memory.id.desc()
        ).limit(limit))
        return list(result.all())

    @staticmethod
    async def versions(db, tenant_id, user_id, memory_id, *, limit=50, offset=0):
        # The history table has no tenant columns of its own. Join the parent
        # and reapply the authorization boundary on every version query.
        stmt = select(MemoryVersion).join(Memory, Memory.id == MemoryVersion.memory_id).where(
            Memory.id == memory_id,
            Memory.tenant_id == tenant_id,
            Memory.user_id == user_id,
            Memory.status == "active",
        ).order_by(MemoryVersion.version.desc(), MemoryVersion.id.desc()).offset(offset).limit(limit)
        return list((await db.scalars(stmt)).all())
