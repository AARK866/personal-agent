from dataclasses import dataclass
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.security import decode_token, unauthorized
from app.core.database import get_db
from app.models.identity import UserRole, Role
from app.repositories import identity_repository as identity_repo
from app.models.advanced import RolePermission

bearer = HTTPBearer(auto_error=False)

@dataclass
class UserContext:
    user_id: int
    tenant_id: int
    tenant_code: str
    roles: list[str]
    permissions: list[str]

async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db)
) -> UserContext:
    if not credentials:
        raise unauthorized("Not authenticated")
    payload = decode_token(credentials.credentials)
    user_id, tenant_id = int(payload["sub"]), payload["tenant_id"]
    tenant = await identity_repo.get_tenant_by_id(db, tenant_id)
    if tenant is None or tenant.status != "active" or tenant.tenant_code != payload["tenant_code"]:
        raise unauthorized("User unavailable")
    user = await identity_repo.get_user_by_id(db, tenant_id, user_id)
    if user is None or not user.is_active:
        raise unauthorized("User unavailable")
    # Roles and permissions are read from the database, not trusted from JWT.
    role_rows = await db.scalars(
        select(Role.role_code).join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id, Role.tenant_id == tenant_id)
    )
    permission_rows = await db.scalars(
        select(RolePermission.permission_code).join(Role, Role.id == RolePermission.role_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id, Role.tenant_id == tenant_id)
    )
    return UserContext(user_id=user.id, tenant_id=tenant_id,
        tenant_code=tenant.tenant_code, roles=list(role_rows),
        permissions=list(permission_rows))

def require_roles(*allowed: str):
    async def checker(ctx: UserContext = Depends(current_user)):
        if not set(ctx.roles).intersection(allowed):
            raise HTTPException(403, "Insufficient role")
        return ctx
    return checker


def require_permissions(*required: str):
    async def checker(ctx: UserContext = Depends(current_user)):
        if "*" not in ctx.permissions and not set(required).issubset(set(ctx.permissions)):
            raise HTTPException(403, "Missing required permission")
        return ctx
    return checker
