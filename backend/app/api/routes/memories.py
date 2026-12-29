from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.schemas.memory import MemoryCreate, MemorySearch, MemoryUpdate, MemoryDuplicateQuery
from app.memory.service import memory_service
from app.memory.schemas import MemoryType

router = APIRouter(prefix="/memories", tags=["memories"])

@router.get("")
async def list_memories(
    memory_type: MemoryType | None = None,
    limit: int = Query(default=100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: UserContext = Depends(require_permissions("memory.read")),
):
    rows = await memory_service.list(db, ctx.tenant_id, ctx.user_id, limit=limit, memory_type=memory_type)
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

@router.post("/duplicates")
async def preview_duplicates(payload: MemoryDuplicateQuery, db: AsyncSession = Depends(get_db),
                             ctx: UserContext = Depends(require_permissions("memory.read"))):
    return await memory_service.duplicate_preview(
        db, ctx.tenant_id, ctx.user_id, payload.memory_type, payload.content, payload.top_k)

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

@router.get("/{memory_id}/versions")
async def list_memory_versions(
    memory_id: int,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    ctx: UserContext = Depends(require_permissions("memory.read")),
):
    rows = await memory_service.versions(
        db, ctx.tenant_id, ctx.user_id, memory_id, limit=limit, offset=offset)
    if rows is None:
        raise HTTPException(404, "Memory not found")
    return [
        {"version": row.version, "old_content": row.old_content,
         "new_content": row.new_content, "change_reason": row.change_reason}
        for row in rows
    ]
