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
from app.security.rbac import PERMISSIONS, has_permissions

bearer = HTTPBearer(auto_error=False)

@dataclass
class UserContext:
    user_id: int
    tenant_id: int
    tenant_code: str
    roles: list[str]
    permissions: list[str]

async def load_user_context(
    db: AsyncSession, tenant_id: int, user_id: int, *, expected_tenant_code: str | None = None
) -> UserContext | None:
    """Resolve live identity and grants for HTTP requests or trusted workers."""
    tenant = await identity_repo.get_tenant_by_id(db, tenant_id)
    if tenant is None or tenant.status != "active":
        return None
    if expected_tenant_code is not None and tenant.tenant_code != expected_tenant_code:
        return None
    user = await identity_repo.get_user_by_id(db, tenant_id, user_id)
    if user is None or not user.is_active:
        return None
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

async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db)
) -> UserContext:
    if not credentials:
        raise unauthorized("Not authenticated")
    payload = decode_token(credentials.credentials)
    ctx = await load_user_context(db, payload["tenant_id"], int(payload["sub"]),
                                  expected_tenant_code=payload["tenant_code"])
    if ctx is None:
        raise unauthorized("User unavailable")
    return ctx


def require_roles(*allowed: str):
    async def checker(ctx: UserContext = Depends(current_user)):
        if not set(ctx.roles).intersection(allowed):
            raise HTTPException(403, "Insufficient role")
        return ctx
    return checker


def require_permissions(*required: str, roles: tuple[str, ...] = ()):
    """Require every capability and, when configured, at least one role."""
    if not required or any(code not in PERMISSIONS for code in required):
        raise ValueError("Route must declare known permissions")

    async def checker(ctx: UserContext = Depends(current_user)):
        if not has_permissions(ctx.permissions, *required):
            raise HTTPException(403, "Missing required permission")
        if roles and not set(ctx.roles).intersection(roles):
            raise HTTPException(403, "Insufficient role")
        return ctx
    return checker
