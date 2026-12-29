"""Scoped queries for the existing memories and memory_versions tables."""

import math

from sqlalchemy import select

from app.models.memory import Memory, MemoryVersion
from app.models.identity import User
from app.memory.deduplication import canonical_content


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
    async def lock_owner(db, tenant_id, user_id):
        # Serialize automatic writes for this owner without holding this lock
        # during the external embedding request. PostgreSQL NO KEY UPDATE
        # allows unrelated foreign-key checks while excluding another writer.
        stmt = select(User.id).where(
            User.tenant_id == tenant_id, User.id == user_id, User.is_active.is_(True)
        ).with_for_update(key_share=True)
        return await db.scalar(stmt)

    @classmethod
    async def exact_ids(cls, db, tenant_id, user_id, memory_type, content, *, limit=1):
        # No migration: scan only this owner's active same-type text, in
        # bounded pages, without loading embeddings or unrelated users.
        key = canonical_content(content)
        base = cls.active_query(tenant_id, user_id).where(
            Memory.memory_type == memory_type
        ).with_only_columns(Memory.id, Memory.content)
        found = []
        last_id = 0
        while len(found) < limit:
            rows = (await db.execute(base.where(Memory.id > last_id)
                                    .order_by(Memory.id).limit(100))).all()
            if not rows:
                break
            for memory_id, text in rows:
                if canonical_content(text) == key:
                    found.append(memory_id)
                    if len(found) == limit:
                        return found
            last_id = rows[-1][0]
        return found

    @staticmethod
    async def lexical_candidates(db, base, query, limit):
        stmt = base.where(Memory.content.icontains(query, autoescape=True)).order_by(
            Memory.importance.desc(), Memory.created_at.desc(), Memory.id.desc()
        ).limit(limit)
        return list((await db.scalars(stmt)).all())

    @staticmethod
    def vector_statement(base, vector, limit):
        # Keep the bare cosine-distance expression as the ORDER BY key so
        # PostgreSQL may use the existing HNSW vector_cosine_ops index.
        distance = Memory.embedding.cosine_distance(vector)
        return base.add_columns(distance.label("distance")).where(
            Memory.embedding.is_not(None)
        ).order_by(distance).limit(limit)

    @classmethod
    async def vector_matches(cls, db, base, vector, limit):
        rows = (await db.execute(cls.vector_statement(base, vector, limit))).all()
        return [(item, distance) for item, distance in rows
                if distance is not None and math.isfinite(distance)]

    @classmethod
    async def vector_candidates(cls, db, base, vector, limit):
        return [item for item, _ in await cls.vector_matches(db, base, vector, limit)]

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
