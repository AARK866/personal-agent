from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.core.security import MAX_ID
from app.models.identity import Role, User, UserRole
from app.models.advanced import RolePermission, ResourceACL
from app.models.agent import Agent, Conversation
from app.models.memory import Memory
from app.models.task import Task
from app.repositories import identity_repository
from app.security.audit import write_audit
from app.security.rbac import ADMIN_ROLES, PERMISSIONS, RESERVED_ROLES

router = APIRouter(prefix="/access-control", tags=["access-control"])
READ_RBAC = Depends(require_permissions("rbac.read", roles=ADMIN_ROLES))
WRITE_RBAC = Depends(require_permissions("rbac.manage", roles=("admin",)))
PathID = Annotated[int, Path(gt=0, le=MAX_ID)]


class RoleCreate(BaseModel):
    role_code: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    role_name: str = Field(min_length=1, max_length=128)


class RolePermissionInput(BaseModel):
    role_id: int = Field(gt=0, le=MAX_ID)
    permission_code: str = Field(min_length=1, max_length=128)


class ACLInput(BaseModel):
    subject_user_id: int = Field(gt=0, le=MAX_ID)
    resource_type: str
    resource_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    permission: str = "read"


async def _commit(db: AsyncSession):
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Access-control record conflicts with existing data") from None


async def _tenant_role(db, ctx, role_id):
    role = await db.scalar(select(Role).where(
        Role.id == role_id, Role.tenant_id == ctx.tenant_id
    ))
    if role is None:
        raise HTTPException(404, "Role not found")
    return role


async def _tenant_user(db, ctx, user_id):
    user = await identity_repository.get_user_by_id(db, ctx.tenant_id, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    return user


@router.get("/permissions")
async def list_permission_catalog(ctx: UserContext = READ_RBAC):
    return [{"code": code, "description": description}
            for code, description in sorted(PERMISSIONS.items())]


@router.get("/roles")
async def list_roles(db: AsyncSession = Depends(get_db), ctx: UserContext = READ_RBAC):
    rows = await db.scalars(select(Role).where(
        Role.tenant_id == ctx.tenant_id).order_by(Role.id))
    return [{"id": x.id, "role_code": x.role_code, "role_name": x.role_name} for x in rows]


@router.post("/roles", status_code=201)
async def create_role(payload: RoleCreate, db: AsyncSession = Depends(get_db), ctx: UserContext = WRITE_RBAC):
    if payload.role_code in RESERVED_ROLES:
        raise HTTPException(403, "Reserved administrative role")
    name = payload.role_name.strip()
    if not name:
        raise HTTPException(422, "Role name must not be blank")
    role = Role(tenant_id=ctx.tenant_id, role_code=payload.role_code, role_name=name)
    db.add(role)
    try:
        await db.flush()
        await write_audit(db, ctx.tenant_id, ctx.user_id, "rbac.role.create",
                          "role", str(role.id), details={"role_code": role.role_code})
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Role code already exists") from None
    return {"id": role.id, "role_code": role.role_code, "role_name": role.role_name}


@router.get("/users")
async def list_users(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                     db: AsyncSession = Depends(get_db), ctx: UserContext = READ_RBAC):
    rows = await identity_repository.list_users(db, ctx.tenant_id, offset=offset, limit=limit)
    return [{"id": user.id, "username": user.username, "nickname": user.nickname,
             "is_active": user.is_active} for user in rows]


@router.get("/users/{user_id}/roles")
async def list_user_roles(user_id: PathID, db: AsyncSession = Depends(get_db), ctx: UserContext = READ_RBAC):
    await _tenant_user(db, ctx, user_id)
    rows = await db.scalars(select(Role).join(UserRole, UserRole.role_id == Role.id)
                           .where(UserRole.user_id == user_id, Role.tenant_id == ctx.tenant_id)
                           .order_by(Role.id))
    return [{"id": role.id, "role_code": role.role_code, "role_name": role.role_name} for role in rows]


@router.post("/users/{user_id}/roles/{role_id}")
async def assign_role(user_id: PathID, role_id: PathID,
                      db: AsyncSession = Depends(get_db), ctx: UserContext = WRITE_RBAC):
    user = await _tenant_user(db, ctx, user_id)
    role = await _tenant_role(db, ctx, role_id)
    if role.role_code in RESERVED_ROLES:
        raise HTTPException(403, "Reserved administrative role")
    if not user.is_active:
        raise HTTPException(409, "User is inactive")
    existing = await db.scalar(select(UserRole).where(
        UserRole.user_id == user.id, UserRole.role_id == role.id
    ))
    if existing is None:
        db.add(UserRole(user_id=user.id, role_id=role.id))
        await write_audit(db, ctx.tenant_id, ctx.user_id, "rbac.role.assign", "user",
                          str(user.id), details={"role_id": role.id})
        await _commit(db)
    return {"user_id": user.id, "role_id": role.id, "assigned": True}


@router.delete("/users/{user_id}/roles/{role_id}")
async def revoke_role(user_id: PathID, role_id: PathID,
                      db: AsyncSession = Depends(get_db), ctx: UserContext = WRITE_RBAC):
    await _tenant_user(db, ctx, user_id)
    role = await _tenant_role(db, ctx, role_id)
    if role.role_code in RESERVED_ROLES:
        raise HTTPException(403, "Reserved administrative role")
    item = await db.scalar(select(UserRole).where(
        UserRole.user_id == user_id, UserRole.role_id == role_id
    ))
    if item is None:
        raise HTTPException(404, "Role membership not found")
    await db.delete(item)
    await write_audit(db, ctx.tenant_id, ctx.user_id, "rbac.role.revoke", "user",
                      str(user_id), details={"role_id": role_id})
    await _commit(db)
    return {"revoked": True}


@router.get("/role-permissions")
async def list_role_permissions(db: AsyncSession = Depends(get_db), ctx: UserContext = READ_RBAC):
    rows = await db.scalars(select(RolePermission).join(Role)
                            .where(Role.tenant_id == ctx.tenant_id).order_by(RolePermission.id))
    return [{"id": x.id, "role_id": x.role_id, "permission_code": x.permission_code} for x in rows]


@router.post("/role-permissions")
async def grant_role_permission(payload: RolePermissionInput, db: AsyncSession = Depends(get_db),
                                ctx: UserContext = WRITE_RBAC):
    role = await _tenant_role(db, ctx, payload.role_id)
    if payload.permission_code not in PERMISSIONS:
        raise HTTPException(422, "Unknown or reserved permission")
    existing = await db.scalar(select(RolePermission).where(
        RolePermission.role_id == role.id, RolePermission.permission_code == payload.permission_code))
    if not existing:
        db.add(RolePermission(role_id=role.id, permission_code=payload.permission_code))
        await write_audit(db, ctx.tenant_id, ctx.user_id, "rbac.permission.grant",
                          "role", str(role.id), details={"permission": payload.permission_code})
        await _commit(db)
    return {"role_id": role.id, "permission_code": payload.permission_code}


@router.delete("/role-permissions/{permission_id}")
async def revoke_role_permission(permission_id: PathID, db: AsyncSession = Depends(get_db),
                                 ctx: UserContext = WRITE_RBAC):
    item = await db.scalar(select(RolePermission).join(Role).where(
        RolePermission.id == permission_id, Role.tenant_id == ctx.tenant_id))
    if item is None:
        raise HTTPException(404, "Permission grant not found")
    role = await _tenant_role(db, ctx, item.role_id)
    if role.role_code == "admin" and item.permission_code == "*":
        raise HTTPException(403, "Bootstrap administrator wildcard is protected")
    code = item.permission_code
    await db.delete(item)
    await write_audit(db, ctx.tenant_id, ctx.user_id, "rbac.permission.revoke",
                      "role", str(role.id), details={"permission": code})
    await _commit(db)
    return {"revoked": True}


@router.post("/acl")
async def grant_acl(payload: ACLInput, db: AsyncSession = Depends(get_db),
                    ctx: UserContext = Depends(require_permissions("acl.write"))):
    if payload.permission not in {"read", "write", "admin"}:
        raise HTTPException(422, "Invalid ACL permission")
    subject = await db.scalar(select(User).where(
        User.id == payload.subject_user_id, User.tenant_id == ctx.tenant_id, User.is_active.is_(True)))
    if not subject: raise HTTPException(404, "Subject user not found")
    try:
        resource_numeric_id = int(payload.resource_id)
    except ValueError:
        raise HTTPException(422, "resource_id must be a numeric database ID")
    if resource_numeric_id > MAX_ID:
        raise HTTPException(422, "resource_id outside database ID range")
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
        await _commit(db)
    return {"granted": True, "sharing_active": False}

@router.get("/acl")
async def list_acl(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("acl.read"))):
    rows = await db.scalars(select(ResourceACL).where(
        ResourceACL.tenant_id == ctx.tenant_id,
        ResourceACL.owner_user_id == ctx.user_id))
    return [{"id": x.id, "resource_type": x.resource_type, "resource_id": x.resource_id,
        "subject_user_id": x.subject_user_id, "permission": x.permission} for x in rows]

@router.delete("/acl/{acl_id}")
async def revoke_acl(acl_id: PathID, db: AsyncSession = Depends(get_db),
                     ctx: UserContext = Depends(require_permissions("acl.write"))):
    item = await db.scalar(select(ResourceACL).where(
        ResourceACL.id == acl_id, ResourceACL.tenant_id == ctx.tenant_id,
        ResourceACL.owner_user_id == ctx.user_id))
    if not item: raise HTTPException(404, "ACL not found")
    await db.delete(item)
    await write_audit(db, ctx.tenant_id, ctx.user_id, "acl.revoke",
        item.resource_type, item.resource_id)
    await _commit(db)
    return {"revoked": True}
