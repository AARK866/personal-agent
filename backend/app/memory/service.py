import asyncio
import logging
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession
from langchain_openai import OpenAIEmbeddings
from app.core.config import settings
from app.models.memory import Memory, MemoryVersion

logger = logging.getLogger(__name__)

class MemoryService:
    def __init__(self):
        self._embedding = None

    def _embeddings(self):
        if not settings.embedding_api_key:
            return None
        if self._embedding is None:
            self._embedding = OpenAIEmbeddings(
                model=settings.embedding_model,
                api_key=settings.embedding_api_key,
                base_url=settings.embedding_base_url,
                dimensions=settings.embedding_dimensions,
            )
        return self._embedding

    async def _vector(self, text: str):
        provider = self._embeddings()
        if provider is None:
            return None
        try:
            return await provider.aembed_query(text)
        except Exception:
            logger.exception("Memory embedding failed; keyword fallback will be used")
            return None

    async def create(self, db, tenant_id, user_id, memory_type, content, importance=0.5,
                     source_type="manual", source_id=None, metadata=None):
        vector = await self._vector(content)
        item = Memory(tenant_id=tenant_id, user_id=user_id, memory_type=memory_type,
            content=content, summary=content[:300], importance=importance,
            source_type=source_type, source_id=source_id,
            metadata_json=metadata or {}, embedding=vector)
        db.add(item)
        await db.commit()
        await db.refresh(item)
        return item

    async def list(self, db, tenant_id, user_id, limit=100):
        result = await db.scalars(select(Memory).where(
            Memory.tenant_id == tenant_id, Memory.user_id == user_id,
            Memory.status == "active"
        ).order_by(Memory.importance.desc(), Memory.created_at.desc()).limit(limit))
        return list(result.all())

    async def search(self, db, tenant_id, user_id, query, memory_types=None, top_k=5):
        base = select(Memory).where(
            Memory.tenant_id == tenant_id, Memory.user_id == user_id, Memory.status == "active"
        )
        if memory_types:
            base = base.where(Memory.memory_type.in_(memory_types))
        lexical_rows = list((await db.scalars(
            base.where(Memory.content.ilike(f"%{query}%"))
            .order_by(Memory.importance.desc(), Memory.created_at.desc()).limit(top_k * 3)
        )).all())
        vector = await self._vector(query)
        vector_rows = []
        if vector is not None:
            try:
                vector_rows = list((await db.scalars(
                    base.where(Memory.embedding.is_not(None))
                    .order_by(Memory.embedding.cosine_distance(vector)).limit(top_k * 3)
                )).all())
            except Exception:
                logger.exception("Vector retrieval failed; falling back to lexical retrieval")
        # Weighted reciprocal-rank fusion keeps lexical search useful for exact terms.
        scores = {}
        objects = {}
        for weight, rows in ((0.45, lexical_rows), (0.55, vector_rows)):
            for rank, row in enumerate(rows, 1):
                objects[row.id] = row
                scores[row.id] = scores.get(row.id, 0.0) + weight / (60 + rank)
        if not scores:
            return lexical_rows[:top_k]
        ranked = sorted(scores, key=scores.get, reverse=True)
        return [objects[i] for i in ranked[:top_k]]

    async def update(self, db, tenant_id, user_id, memory_id, content, reason=None):
        item = await db.scalar(select(Memory).where(
            Memory.id == memory_id, Memory.tenant_id == tenant_id,
            Memory.user_id == user_id, Memory.status == "active"))
        if not item:
            return None
        version = await db.scalar(select(func.max(MemoryVersion.version)).where(
            MemoryVersion.memory_id == item.id))
        db.add(MemoryVersion(memory_id=item.id, version=(version or 0) + 1,
            old_content=item.content, new_content=content, change_reason=reason))
        item.content, item.summary, item.embedding = content, content[:300], await self._vector(content)
        await db.commit()
        await db.refresh(item)
        return item

    async def forget(self, db, tenant_id, user_id, memory_id):
        item = await db.scalar(select(Memory).where(
            Memory.id == memory_id, Memory.tenant_id == tenant_id, Memory.user_id == user_id))
        if not item:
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
                  "只返回 JSON 数组，每项包含 memory_type(profile/preference/semantic/episodic), "
                  "content, importance(0到1)。不要提取一次性闲聊、密码或敏感信息。")
        try:
            result = await model.ainvoke([SystemMessage(content=prompt), HumanMessage(content=text)])
            raw = str(result.content).strip().removeprefix("```json").removesuffix("```").strip()
            records = json.loads(raw)
            saved = []
            for record in records[:5]:
                content = str(record.get("content", "")).strip()
                if len(content) < 8:
                    continue
                duplicates = await self.search(db, tenant_id, user_id, content, top_k=3)
                if any(x.content.lower() == content.lower() for x in duplicates):
                    continue
                memory_type = record.get("memory_type", "semantic")
                if memory_type not in {"profile", "preference", "semantic", "episodic", "task", "relationship"}:
                    memory_type = "semantic"
                saved.append(await self.create(db, tenant_id, user_id,
                    memory_type, content,
                    float(max(0, min(1, record.get("importance", 0.6)))),
                    "conversation", str(conversation_id)))
            return saved
        except Exception:
            logger.exception("Memory extraction failed")
            return []

memory_service = MemoryService()
