from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.dependencies import require_permissions, UserContext
from app.security.rbac import has_permissions
from app.core.database import get_db
from app.models.advanced import Automation

router = APIRouter(prefix="/automations", tags=["automations"])
class AutomationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=256)
    interval_seconds: int = Field(default=3600, ge=60, le=31536000)
    task_template: dict = Field(default_factory=dict)
    enabled: bool = True

@router.get("")
async def list_automations(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("automation.read"))):
    rows = await db.scalars(select(Automation).where(
        Automation.tenant_id == ctx.tenant_id, Automation.user_id == ctx.user_id))
    return [{"id": x.id, "name": x.name, "interval_seconds": x.interval_seconds,
             "next_run_at": x.next_run_at, "enabled": x.enabled, "last_run_at": x.last_run_at} for x in rows]

@router.post("")
async def create_automation(payload: AutomationCreate, db: AsyncSession = Depends(get_db),
                            ctx: UserContext = Depends(require_permissions("automation.write", "task.create", "agent.execute"))):
    item = Automation(tenant_id=ctx.tenant_id, user_id=ctx.user_id, name=payload.name,
        trigger_type="interval", interval_seconds=payload.interval_seconds,
        next_run_at=datetime.now(timezone.utc)+timedelta(seconds=payload.interval_seconds),
        task_template=payload.task_template, enabled=payload.enabled)
    db.add(item); await db.commit(); await db.refresh(item)
    return {"id": item.id, "name": item.name, "next_run_at": item.next_run_at}

@router.patch("/{automation_id}")
async def toggle_automation(automation_id: int, enabled: bool,
                            db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("automation.write"))):
    item = await db.scalar(select(Automation).where(Automation.id == automation_id,
        Automation.tenant_id == ctx.tenant_id, Automation.user_id == ctx.user_id))
    if not item: raise HTTPException(404, "Automation not found")
    if enabled and not has_permissions(ctx.permissions, "task.create", "agent.execute"):
        raise HTTPException(403, "Missing required permission")
    item.enabled = enabled; await db.commit()
    return {"id": item.id, "enabled": item.enabled}

@router.delete("/{automation_id}")
async def delete_automation(automation_id: int, db: AsyncSession = Depends(get_db),
                            ctx: UserContext = Depends(require_permissions("automation.write"))):
    item = await db.scalar(select(Automation).where(Automation.id == automation_id,
        Automation.tenant_id == ctx.tenant_id, Automation.user_id == ctx.user_id))
    if not item: raise HTTPException(404, "Automation not found")
    await db.delete(item); await db.commit()
    return {"deleted": True}
