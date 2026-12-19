from asyncio import to_thread

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.identity import Role, UserRole
from app.repositories import identity_repository as identity_repo
from app.core.security import verify_password, create_access_token, unauthorized
from app.core.config import settings

async def login(db: AsyncSession, tenant_code: str, username: str, password: str):
    tenant = await identity_repo.get_tenant_by_code(db, tenant_code)
    user = None
    if tenant is not None and tenant.status == "active":
        user = await identity_repo.get_user_by_username(db, tenant.id, username)
    eligible = user is not None and user.is_active is True
    # bcrypt is CPU-intensive: do not block the async request event loop.
    # Missing/inactive accounts never authenticate even if verification is altered.
    hashed = user.password_hash if eligible else None
    password_valid = await to_thread(verify_password, password, hashed)
    if not eligible or not password_valid:
        raise unauthorized("租户、用户名或密码错误")
    roles = list((await db.scalars(
        select(Role.role_code).join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id, Role.tenant_id == tenant.id)
    )).all())
    token = create_access_token(str(user.id), tenant.id, tenant.tenant_code, roles)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.access_token_minutes * 60,
        "user": {"id": user.id, "tenant_id": tenant.id, "tenant_code": tenant.tenant_code,
                 "username": user.username, "nickname": user.nickname, "roles": roles}
    }
