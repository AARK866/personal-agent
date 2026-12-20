from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.models.advanced import AuditLog

router = APIRouter(prefix="/audit-logs", tags=["audit"])
@router.get("")
async def list_audit_logs(limit: int = 100, db: AsyncSession = Depends(get_db),
                          ctx: UserContext = Depends(require_permissions("audit.read", roles=("admin", "security_admin")))):
    if not set(ctx.roles).intersection({"admin", "security_admin"}):
        raise HTTPException(403, "需要管理员或安全管理员权限")
    rows = await db.scalars(select(AuditLog).where(
        AuditLog.tenant_id == ctx.tenant_id).order_by(AuditLog.id.desc()).limit(min(max(limit, 1), 500)))
    return [{"id": x.id, "actor_user_id": x.actor_user_id, "action": x.action,
             "resource_type": x.resource_type, "resource_id": x.resource_id,
             "outcome": x.outcome, "details": x.details, "created_at": x.created_at} for x in rows]
