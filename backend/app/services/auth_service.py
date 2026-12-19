from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException
from app.models.identity import Role, UserRole
from app.repositories import identity_repository as identity_repo
from app.core.security import verify_password, create_access_token
from app.core.config import settings

async def login(db: AsyncSession, tenant_code: str, username: str, password: str):
    tenant = await identity_repo.get_tenant_by_code(db, tenant_code)
    if not tenant or tenant.status != "active":
        raise HTTPException(401, "租户、用户名或密码错误")
    user = await identity_repo.get_user_by_username(db, tenant.id, username)
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        raise HTTPException(401, "租户、用户名或密码错误")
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
