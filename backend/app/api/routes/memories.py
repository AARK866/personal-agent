from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.schemas.memory import MemoryCreate, MemorySearch, MemoryUpdate
from app.memory.service import memory_service

router = APIRouter(prefix="/memories", tags=["memories"])

@router.get("")
async def list_memories(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("memory.read"))):
    rows = await memory_service.list(db, ctx.tenant_id, ctx.user_id)
    return [{"id": x.id, "type": x.memory_type, "content": x.content,
             "importance": x.importance, "source_type": x.source_type,
             "created_at": x.created_at} for x in rows]

@router.post("")
async def create_memory(payload: MemoryCreate, db: AsyncSession = Depends(get_db),
                        ctx: UserContext = Depends(require_permissions("memory.write"))):
    item = await memory_service.create(db, ctx.tenant_id, ctx.user_id,
        payload.memory_type, payload.content, payload.importance)
    return {"id": item.id, "content": item.content}

@router.post("/search")
async def search_memories(payload: MemorySearch, db: AsyncSession = Depends(get_db),
                          ctx: UserContext = Depends(require_permissions("memory.read"))):
    rows = await memory_service.search(db, ctx.tenant_id, ctx.user_id,
        payload.query, payload.memory_types, payload.top_k)
    return [{"id": x.id, "type": x.memory_type, "content": x.content,
             "importance": x.importance} for x in rows]

@router.put("/{memory_id}")
async def update_memory(memory_id: int, payload: MemoryUpdate,
                        db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("memory.write"))):
    item = await memory_service.update(db, ctx.tenant_id, ctx.user_id,
        memory_id, payload.content, payload.reason)
    if not item: raise HTTPException(404, "Memory not found")
    return {"id": item.id, "content": item.content}

@router.delete("/{memory_id}")
async def forget_memory(memory_id: int, db: AsyncSession = Depends(get_db),
                        ctx: UserContext = Depends(require_permissions("memory.write"))):
    ok = await memory_service.forget(db, ctx.tenant_id, ctx.user_id, memory_id)
    if not ok: raise HTTPException(404, "Memory not found")
    return {"deleted": True}
