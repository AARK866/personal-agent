from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import current_user, UserContext
from app.models.identity import Role, User
from app.models.advanced import RolePermission, ResourceACL
from app.models.agent import Agent, Conversation
from app.models.memory import Memory
from app.models.task import Task
from app.security.audit import write_audit

router = APIRouter(prefix="/access-control", tags=["access-control"])
class RolePermissionInput(BaseModel):
    role_id: int
    permission_code: str = Field(min_length=2, max_length=128)
class ACLInput(BaseModel):
    subject_user_id: int
    resource_type: str
    resource_id: str
    permission: str = "read"

def admin_only(ctx):
    if not set(ctx.roles).intersection({"admin", "security_admin"}):
        raise HTTPException(403, "Admin role required")

@router.get("/role-permissions")
async def list_role_permissions(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(current_user)):
    admin_only(ctx)
    rows = await db.scalars(select(RolePermission).join(Role).where(Role.tenant_id == ctx.tenant_id))
    return [{"id": x.id, "role_id": x.role_id, "permission_code": x.permission_code} for x in rows]

@router.post("/role-permissions")
async def grant_role_permission(payload: RolePermissionInput, db: AsyncSession = Depends(get_db),
                                ctx: UserContext = Depends(current_user)):
    admin_only(ctx)
    role = await db.scalar(select(Role).where(Role.id == payload.role_id, Role.tenant_id == ctx.tenant_id))
    if not role: raise HTTPException(404, "Role not found")
    existing = await db.scalar(select(RolePermission).where(
        RolePermission.role_id == role.id, RolePermission.permission_code == payload.permission_code))
    if not existing:
        db.add(RolePermission(role_id=role.id, permission_code=payload.permission_code))
        await write_audit(db, ctx.tenant_id, ctx.user_id, "rbac.permission.grant",
                          "role", str(role.id), details={"permission": payload.permission_code})
        await db.commit()
    return {"role_id": role.id, "permission_code": payload.permission_code}

@router.post("/acl")
async def grant_acl(payload: ACLInput, db: AsyncSession = Depends(get_db),
                    ctx: UserContext = Depends(current_user)):
    if payload.permission not in {"read", "write", "admin"}:
        raise HTTPException(422, "Invalid ACL permission")
    subject = await db.scalar(select(User).where(
        User.id == payload.subject_user_id, User.tenant_id == ctx.tenant_id))
    if not subject: raise HTTPException(404, "Subject user not found")
    try:
        resource_numeric_id = int(payload.resource_id)
    except ValueError:
        raise HTTPException(422, "resource_id must be a numeric database ID")
    ownership_queries = {
        "agent": select(Agent.id).where(Agent.id == resource_numeric_id,
            Agent.tenant_id == ctx.tenant_id, Agent.owner_user_id == ctx.user_id),
        "conversation": select(Conversation.id).where(Conversation.id == resource_numeric_id,
            Conversation.tenant_id == ctx.tenant_id, Conversation.user_id == ctx.user_id),
        "memory": select(Memory.id).where(Memory.id == resource_numeric_id,
            Memory.tenant_id == ctx.tenant_id, Memory.user_id == ctx.user_id),
        "task": select(Task.id).where(Task.id == resource_numeric_id,
            Task.tenant_id == ctx.tenant_id, Task.user_id == ctx.user_id),
    }
    ownership_query = ownership_queries.get(payload.resource_type)
    if ownership_query is None:
        raise HTTPException(422, "Unsupported ACL resource_type")
    owned_resource_id = await db.scalar(ownership_query)
    if owned_resource_id is None:
        raise HTTPException(404, "Resource not found or not owned by current user")
    existing = await db.scalar(select(ResourceACL).where(
        ResourceACL.tenant_id == ctx.tenant_id, ResourceACL.owner_user_id == ctx.user_id,
        ResourceACL.subject_user_id == subject.id, ResourceACL.resource_type == payload.resource_type,
        ResourceACL.resource_id == payload.resource_id, ResourceACL.permission == payload.permission))
    if not existing:
        db.add(ResourceACL(tenant_id=ctx.tenant_id, owner_user_id=ctx.user_id,
            subject_user_id=subject.id, resource_type=payload.resource_type,
            resource_id=payload.resource_id, permission=payload.permission))
        await write_audit(db, ctx.tenant_id, ctx.user_id, "acl.grant",
            payload.resource_type, payload.resource_id, details={"subject_user_id": subject.id,
            "permission": payload.permission})
        await db.commit()
    return {"granted": True}

@router.get("/acl")
async def list_acl(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(current_user)):
    rows = await db.scalars(select(ResourceACL).where(
        ResourceACL.tenant_id == ctx.tenant_id,
        ResourceACL.owner_user_id == ctx.user_id))
    return [{"id": x.id, "resource_type": x.resource_type, "resource_id": x.resource_id,
        "subject_user_id": x.subject_user_id, "permission": x.permission} for x in rows]

@router.delete("/acl/{acl_id}")
async def revoke_acl(acl_id: int, db: AsyncSession = Depends(get_db),
                     ctx: UserContext = Depends(current_user)):
    item = await db.scalar(select(ResourceACL).where(
        ResourceACL.id == acl_id, ResourceACL.tenant_id == ctx.tenant_id,
        ResourceACL.owner_user_id == ctx.user_id))
    if not item: raise HTTPException(404, "ACL not found")
    await db.delete(item)
    await write_audit(db, ctx.tenant_id, ctx.user_id, "acl.revoke",
        item.resource_type, item.resource_id)
    await db.commit()
    return {"revoked": True}
