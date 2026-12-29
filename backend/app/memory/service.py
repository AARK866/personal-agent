import logging
from sqlalchemy import select, func
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from app.core.config import settings
from app.models.memory import Memory, MemoryVersion
from app.memory.repository import MemoryRepository
from app.memory.embedding import EmbeddingAdapter
from app.memory.retrieval import fuse_candidates
from app.memory.schemas import ExtractedMemory, MemoryType
from app.schemas.memory import MemoryUpdate

logger = logging.getLogger(__name__)

class MemoryService:
    def __init__(self, embedding=None):
        self.embedding = embedding if embedding is not None else EmbeddingAdapter()

    async def _vector(self, text: str):
        return await self.embedding.embed(text)

    async def create(self, db, tenant_id, user_id, memory_type, content, importance=0.5,
                     source_type="manual", source_id=None, metadata=None, confidence=0.8):
        payload = ExtractedMemory(memory_type=memory_type, content=content,
                                  importance=importance, confidence=confidence)
        content = payload.content
        vector = await self._vector(content)
        item = Memory(tenant_id=tenant_id, user_id=user_id, memory_type=payload.memory_type.value,
            content=content, summary=content[:300], importance=payload.importance,
            confidence=payload.confidence,
            source_type=source_type, source_id=source_id,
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

    async def extract_from_conversation(self, db, tenant_id, user_id, conversation_id, text):
        # Extraction is model-assisted but schema constrained; failures never block chat.
        if not settings.llm_api_key:
            return []
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import SystemMessage, HumanMessage
        import json
        model = ChatOpenAI(model=settings.llm_model, api_key=settings.llm_api_key,
            base_url=settings.llm_base_url, temperature=0)
        prompt = ("从对话中提取值得长期保存的用户事实、偏好、目标和稳定上下文。"
                  "只返回 JSON 数组，每项包含 memory_type(profile/preference/semantic/episodic/task/relationship), "
                  "content, importance(0到1), confidence(0到1)。不要提取一次性闲聊、密码或敏感信息。")
        try:
            result = await model.ainvoke([SystemMessage(content=prompt), HumanMessage(content=text)])
            raw = str(result.content).strip().removeprefix("```json").removesuffix("```").strip()
            records = json.loads(raw)
            if not isinstance(records, list):
                return []
            saved = []
            for record in records[:5]:
                try:
                    candidate = ExtractedMemory.model_validate(record)
                except ValidationError:
                    # One malformed model candidate must not poison the batch.
                    continue
                if len(candidate.content) < 8:
                    continue
                duplicates = await self.search(db, tenant_id, user_id, candidate.content, top_k=3)
                if any(x.content.lower() == candidate.content.lower() for x in duplicates):
                    continue
                saved.append(await self.create(db, tenant_id, user_id,
                    candidate.memory_type, candidate.content, candidate.importance,
                    "conversation", str(conversation_id), confidence=candidate.confidence))
            return saved
        except Exception:
            logger.exception("Memory extraction failed")
            return []

memory_service = MemoryService()
