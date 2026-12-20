from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.models.task import Task, TaskEvent
from app.models.agent import Agent
from app.tasks.jobs import execute_agent_task

router = APIRouter(prefix="/tasks", tags=["tasks"])
class TaskCreate(BaseModel):
    task_name: str = Field(min_length=2, max_length=256)
    prompt: str = Field(min_length=1, max_length=20000)
    agent_id: int | None = None
    priority: int = Field(default=5, ge=1, le=10)

@router.post("")
async def create_task(payload: TaskCreate, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                     db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("task.create", "agent.execute"))):
    if payload.agent_id is not None:
        agent = await db.scalar(select(Agent).where(
            Agent.id == payload.agent_id, Agent.tenant_id == ctx.tenant_id,
            Agent.owner_user_id == ctx.user_id, Agent.status == "active"))
        if not agent:
            raise HTTPException(404, "Agent not found")
    if idempotency_key:
        old = await db.scalar(select(Task).where(Task.tenant_id == ctx.tenant_id,
            Task.user_id == ctx.user_id, Task.idempotency_key == idempotency_key))
        if old: return {"id": old.id, "status": old.status, "idempotent": True}
    item = Task(tenant_id=ctx.tenant_id, user_id=ctx.user_id, agent_id=payload.agent_id,
        task_name=payload.task_name, priority=payload.priority, input_data={"prompt": payload.prompt},
        idempotency_key=idempotency_key)
    db.add(item)
    try:
        await db.flush()
        db.add(TaskEvent(task_id=item.id, event_type="created", event_data={"source": "api"}))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if idempotency_key:
            existing = await db.scalar(select(Task).where(Task.tenant_id == ctx.tenant_id,
                Task.user_id == ctx.user_id, Task.idempotency_key == idempotency_key))
            if existing:
                return {"id": existing.id, "status": existing.status, "idempotent": True}
        raise HTTPException(409, "Task conflicts with an existing record")
    await db.refresh(item)
    execute_agent_task.delay(item.id)
    return {"id": item.id, "status": item.status}

@router.get("")
async def list_tasks(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("task.read"))):
    rows = await db.scalars(select(Task).where(Task.tenant_id == ctx.tenant_id,
        Task.user_id == ctx.user_id).order_by(Task.id.desc()).limit(100))
    return [{"id": x.id, "name": x.task_name, "status": x.status,
             "created_at": x.created_at} for x in rows]

@router.get("/{task_id}")
async def get_task(task_id: int, db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("task.read"))):
    item = await db.scalar(select(Task).where(Task.id == task_id,
        Task.tenant_id == ctx.tenant_id, Task.user_id == ctx.user_id))
    if not item: raise HTTPException(404, "Task not found")
    events = await db.scalars(select(TaskEvent).where(TaskEvent.task_id == item.id).order_by(TaskEvent.id))
    return {"id": item.id, "name": item.task_name, "status": item.status,
        "result": item.result_data, "error": item.error_message,
        "events": [{"type": e.event_type, "data": e.event_data} for e in events]}
