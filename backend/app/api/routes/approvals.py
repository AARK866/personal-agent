from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.models.task import Approval
from app.models.advanced import ToolExecution
from app.security.audit import write_audit

router = APIRouter(prefix="/approvals", tags=["approvals"])
class ApprovalDecision(BaseModel):
    comment: str | None = None

@router.get("")
async def list_approvals(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("approval.read"))):
    stmt = select(Approval).where(Approval.tenant_id == ctx.tenant_id, Approval.status == "pending")
    if not set(ctx.roles).intersection({"admin", "security_admin"}):
        stmt = stmt.where(Approval.user_id == ctx.user_id)
    rows = await db.scalars(stmt.order_by(Approval.id.desc()))
    return [{"id": x.id, "task_id": x.task_id, "action": x.action_name,
             "risk_level": x.risk_level, "payload": x.action_payload,
             "created_at": x.created_at} for x in rows]

async def _decide(approval_id, payload, decision, db, ctx):
    stmt = select(Approval).where(
        Approval.id == approval_id, Approval.tenant_id == ctx.tenant_id,
        Approval.status == "pending")
    if not set(ctx.roles).intersection({"admin", "security_admin"}):
        stmt = stmt.where(Approval.user_id == ctx.user_id)
    item = await db.scalar(stmt.with_for_update())
    if not item: raise HTTPException(404, "Pending approval not found")
    item.status = decision
    item.comment = payload.comment
    if decision == "approved":
        execution = await db.scalar(select(ToolExecution).where(
            ToolExecution.approval_id == item.id, ToolExecution.tenant_id == ctx.tenant_id))
        if execution: execution.status = "approved"
    await write_audit(db, ctx.tenant_id, ctx.user_id, f"approval.{decision}",
                      "approval", str(item.id), details={"action": item.action_name})
    await db.commit()
    return {"id": item.id, "status": item.status}

@router.post("/{approval_id}/approve")
async def approve(approval_id: int, payload: ApprovalDecision,
                  db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("approval.decide", roles=("admin", "security_admin")))):
    return await _decide(approval_id, payload, "approved", db, ctx)

@router.post("/{approval_id}/reject")
async def reject(approval_id: int, payload: ApprovalDecision,
                 db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("approval.decide", roles=("admin", "security_admin")))):
    return await _decide(approval_id, payload, "rejected", db, ctx)
