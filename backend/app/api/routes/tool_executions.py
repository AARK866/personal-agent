from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.models.advanced import ToolExecution
from app.models.task import Approval, Task
from app.mcp.policy import authorize_tool
from app.security.audit import write_audit

router = APIRouter(prefix="/tool-executions", tags=["tool-executions"])
class ToolExecutionRequest(BaseModel):
    tool_name: str = Field(min_length=2, max_length=128)
    action: str = "read"
    arguments: dict = Field(default_factory=dict)
    task_name: str = "工具调用审批"

@router.post("")
async def request_execution(payload: ToolExecutionRequest, db: AsyncSession = Depends(get_db),
                            ctx: UserContext = Depends(require_permissions("tool.execute"))):
    try:
        policy = authorize_tool(payload.action, ctx.roles)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    execution = ToolExecution(tenant_id=ctx.tenant_id, user_id=ctx.user_id,
        tool_name=payload.tool_name, arguments=payload.arguments,
        status="pending_approval" if policy.requires_approval else "authorized",
        risk_level=policy.risk_level)
    db.add(execution); await db.flush()
    if policy.requires_approval:
        task = Task(tenant_id=ctx.tenant_id, user_id=ctx.user_id, task_name=payload.task_name,
                    task_type="tool_approval", status="waiting_approval", input_data={})
        db.add(task); await db.flush()
        approval = Approval(tenant_id=ctx.tenant_id, user_id=ctx.user_id, task_id=task.id,
            action_name=payload.tool_name, action_payload=payload.arguments,
            risk_level=policy.risk_level)
        db.add(approval); await db.flush()
        execution.approval_id = approval.id
    await write_audit(db, ctx.tenant_id, ctx.user_id, "tool.request",
        "tool_execution", str(execution.id), details={"tool": payload.tool_name,
        "risk_level": policy.risk_level, "status": execution.status})
    await db.commit()
    return {"id": execution.id, "status": execution.status,
            "approval_id": execution.approval_id, "risk_level": execution.risk_level}

@router.get("")
async def list_executions(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("tool.read"))):
    from sqlalchemy import select
    rows = await db.scalars(select(ToolExecution).where(
        ToolExecution.tenant_id == ctx.tenant_id, ToolExecution.user_id == ctx.user_id
    ).order_by(ToolExecution.id.desc()).limit(100))
    return [{"id": x.id, "tool_name": x.tool_name, "status": x.status,
             "risk_level": x.risk_level, "approval_id": x.approval_id} for x in rows]
