from dataclasses import dataclass
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.security import decode_token
from app.core.database import get_db
from app.models.identity import User, UserRole, Role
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
        raise HTTPException(401, "Not authenticated")
    payload = decode_token(credentials.credentials)
    try:
        user_id, tenant_id = int(payload["sub"]), int(payload["tenant_id"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Invalid token subject")
    user = await db.scalar(select(User).where(
        User.id == user_id, User.tenant_id == tenant_id, User.is_active.is_(True)
    ))
    if not user:
        raise HTTPException(401, "User unavailable")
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
        tenant_code=payload.get("tenant_code", ""), roles=list(role_rows),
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
