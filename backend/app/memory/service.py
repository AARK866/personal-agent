import logging
from sqlalchemy import select, func
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from app.core.config import settings
from app.models.memory import Memory, MemoryVersion
from app.memory.repository import MemoryRepository
from app.memory.embedding import EmbeddingAdapter
from app.memory.extraction import MemoryExtractor
from app.memory.deduplication import canonical_content, merge_observation
from app.memory.retrieval import fuse_candidates
from app.memory.schemas import ExtractedMemory, MemoryType
from app.schemas.memory import MemoryUpdate

logger = logging.getLogger(__name__)

class MemoryService:
    def __init__(self, embedding=None, extractor=None):
        self.embedding = embedding if embedding is not None else EmbeddingAdapter()
        self.extractor = extractor if extractor is not None else MemoryExtractor()

    async def _vector(self, text: str):
        return await self.embedding.embed(text)

    async def create(self, db, tenant_id, user_id, memory_type, content, importance=0.5,
                     source_type="manual", source_id=None, metadata=None, confidence=0.8):
        payload = ExtractedMemory(memory_type=memory_type, content=content,
                                  importance=importance, confidence=confidence)
        content = payload.content
        vector = await self._vector(content)
        return await self._insert(db, tenant_id, user_id, payload, vector,
                                  source_type, source_id, metadata)

    async def _insert(self, db, tenant_id, user_id, payload, vector, source_type, source_id, metadata):
        item = Memory(tenant_id=tenant_id, user_id=user_id, memory_type=payload.memory_type.value,
            content=payload.content, summary=payload.content[:300], importance=payload.importance,
            confidence=payload.confidence, source_type=source_type, source_id=source_id,
            metadata_json=metadata or {}, embedding=vector)
        db.add(item)
        await db.commit()
        await db.refresh(item)
        return item

    async def list(self, db, tenant_id, user_id, limit=100, memory_type=None):
        kind = MemoryType(memory_type).value if memory_type is not None else None
        return await MemoryRepository.list_active(
            db, tenant_id, user_id, limit=limit, memory_type=kind)

    async def search(self, db, tenant_id, user_id, query, memory_types=None, top_k=5):
        query = query.strip()
        if not 1 <= top_k <= 30:
            raise ValueError("top_k must be between 1 and 30")
        if not query:
            return []
        base = MemoryRepository.active_query(tenant_id, user_id)
        if memory_types:
            base = base.where(Memory.memory_type.in_([MemoryType(kind).value for kind in memory_types]))
        limit = top_k * 3
        lexical_rows = await MemoryRepository.lexical_candidates(db, base, query, limit)
        vector = await self._vector(query)
        if vector is None:
            return lexical_rows[:top_k]
        try:
            # PostgreSQL aborts a transaction after a failed SQL statement.
            # Roll back only the vector query to a savepoint, preserving the
            # request transaction and the already-fetched keyword results.
            async with db.begin_nested():
                vector_rows = await MemoryRepository.vector_candidates(db, base, vector, limit)
        except SQLAlchemyError as exc:
            if not db.is_active or (isinstance(exc, DBAPIError) and exc.connection_invalidated):
                raise
            logger.warning("Memory vector retrieval failed; using lexical fallback")
            return lexical_rows[:top_k]
        return fuse_candidates(lexical_rows, vector_rows, top_k)

    async def update(self, db, tenant_id, user_id, memory_id, content, reason=None):
        payload = MemoryUpdate(content=content, reason=reason)
        # PostgreSQL row lock serializes writers and the next version number
        # for one memory. The record and version commit in one transaction.
        item = await MemoryRepository.get_active(db, tenant_id, user_id, memory_id, lock=True)
        if item is None:
            return None
        if item.content == payload.content:
            await db.commit()
            await db.refresh(item)
            return item
        version = await db.scalar(select(func.max(MemoryVersion.version)).where(
            MemoryVersion.memory_id == item.id))
        db.add(MemoryVersion(memory_id=item.id, version=(version or 0) + 1,
            old_content=item.content, new_content=payload.content, change_reason=payload.reason))
        item.content = payload.content
        item.summary = payload.content[:300]
        item.embedding = await self._vector(payload.content)
        await db.commit()
        await db.refresh(item)
        return item

    async def versions(self, db, tenant_id, user_id, memory_id, limit=50, offset=0):
        item = await MemoryRepository.get_active(db, tenant_id, user_id, memory_id)
        if item is None:
            return None
        return await MemoryRepository.versions(
            db, tenant_id, user_id, memory_id, limit=limit, offset=offset)

    async def forget(self, db, tenant_id, user_id, memory_id):
        item = await MemoryRepository.get_for_forget(db, tenant_id, user_id, memory_id)
        if item is None:
            return False
        item.status = "deleted"
        item.embedding = None
        await db.commit()
        return True

    async def duplicate_preview(self, db, tenant_id, user_id, memory_type, content, top_k=5):
        """Read-only exact/semantic candidates. Similarity is advisory only."""
        kind = MemoryType(memory_type).value
        base = MemoryRepository.active_query(tenant_id, user_id).where(
            Memory.memory_type == kind)
        ids = await MemoryRepository.exact_ids(db, tenant_id, user_id, kind, content, limit=top_k)
        result = []
        seen = set()
        if ids:
            rows = list((await db.scalars(base.where(Memory.id.in_(ids)).order_by(Memory.id))).all())
            for row in rows:
                if canonical_content(row.content) == canonical_content(content):
                    result.append({"id": row.id, "content": row.content, "match_type": "exact", "similarity": 1.0})
                    seen.add(row.id)
        if len(result) >= top_k:
            return result[:top_k]
        vector = await self._vector(content)
        if vector is None:
            return result
        try:
            async with db.begin_nested():
                matches = await MemoryRepository.vector_matches(db, base, vector, top_k * 3)
        except SQLAlchemyError as exc:
            if not db.is_active or (isinstance(exc, DBAPIError) and exc.connection_invalidated):
                raise
            logger.warning("Memory duplicate vector lookup failed; using exact matches only")
            return result
        for row, distance in matches:
            similarity = max(-1.0, min(1.0, 1.0 - distance))
            if row.id not in seen and similarity >= settings.memory_duplicate_similarity_threshold:
                result.append({"id": row.id, "content": row.content,
                               "match_type": "similar", "similarity": similarity})
                seen.add(row.id)
                if len(result) == top_k:
                    break
        return result

    async def _persist_extracted(self, db, tenant_id, user_id, conversation_id, candidate):
        kind = candidate.memory_type.value
        # Avoid embedding cost for an already observed exact fact. Repeat the
        # check under an owner lock to serialize competing automatic writers.
        prior = await MemoryRepository.exact_ids(db, tenant_id, user_id, kind, candidate.content)
        vector = None if prior else await self._vector(candidate.content)
        if await MemoryRepository.lock_owner(db, tenant_id, user_id) is None:
            await db.rollback()
            return None
        ids = await MemoryRepository.exact_ids(db, tenant_id, user_id, kind, candidate.content)
        if ids:
            item = await MemoryRepository.get_active(db, tenant_id, user_id, ids[0], lock=True)
            # A manual modification/forget can race with the exact scan.
            # Recheck the locked row before modifying metadata or scores.
            if (item is not None and item.memory_type == kind
                    and canonical_content(item.content) == canonical_content(candidate.content)):
                merge_observation(item, candidate, conversation_id)
            await db.commit()
            return None
        if prior:
            # A concurrently removed/edited match should not be recreated
            # by this already-running extraction.
            await db.commit()
            return None
        return await self._insert(db, tenant_id, user_id, candidate, vector,
                                  "conversation", str(conversation_id),
                                  {"observed_conversation_ids": [str(conversation_id)]})

    async def extract_from_conversation(self, db, tenant_id, user_id, conversation_id, text):
        """Best effort: return newly inserted rows, not existing merged rows."""
        candidates = await self.extractor.extract(text)
        saved = []
        for candidate in candidates:
            try:
                item = await self._persist_extracted(db, tenant_id, user_id, conversation_id, candidate)
                if item is not None:
                    # Retain a loaded snapshot even if a later observation
                    # fails and rolls back (rollback expires attached rows).
                    db.expunge(item)
                    saved.append(item)
            except Exception:
                # Each observation owns its transaction. Preserve already
                # committed rows, but never continue using a failed session.
                await db.rollback()
                logger.warning("Memory extraction write failed; remaining candidates skipped")
                break
        return saved

memory_service = MemoryService()
