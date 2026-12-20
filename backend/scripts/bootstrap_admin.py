"""Initialize the configured tenant, administrator, role and default agent.

Run once at a time against a deliberately selected development database.
Existing passwords, inactive accounts, and agent configuration are preserved.
"""
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, settings
from app.core.database import SessionLocal
from app.models.advanced import RolePermission
from app.models.agent import Agent
from app.models.identity import Role, UserRole
from app.repositories import identity_repository as identity_repo
from app.services import identity_service


class BootstrapError(RuntimeError):
    """An existing state needs operator attention, not automatic repair."""


async def initialize_admin(db: AsyncSession, config: Settings) -> tuple[str, str]:
    """Prepare all writes in the caller's transaction; never commit here."""
    tenant = await identity_repo.get_tenant_by_code(db, config.default_tenant_code)
    if tenant is None:
        tenant = await identity_service.create_tenant(
            db, tenant_code=config.default_tenant_code, name="Demo Tenant"
        )
    if tenant.status != "active":
        raise BootstrapError("Configured tenant is inactive; refusing bootstrap")

    user = await identity_repo.get_user_by_username(
        db, tenant.id, config.default_admin_username
    )
    if user is None:
        if (getattr(config, "app_env", "local").strip().lower() in {"prod", "production"}
                and config.default_admin_password == "ChangeThis-Immediately!"):
            raise BootstrapError("Set a non-default administrator password before initialization")
        user = await identity_service.create_user(
            db, tenant_id=tenant.id, username=config.default_admin_username,
            email=config.default_admin_email, nickname="系统管理员",
            password=config.default_admin_password,
        )
    if not user.is_active:
        raise BootstrapError("Configured administrator is inactive; refusing bootstrap")

    role = await db.scalar(select(Role).where(
        Role.tenant_id == tenant.id, Role.role_code == "admin"))
    if role is None:
        role = Role(tenant_id=tenant.id, role_code="admin", role_name="管理员")
        db.add(role)
        await db.flush()

    membership = await db.scalar(select(UserRole).where(
        UserRole.user_id == user.id, UserRole.role_id == role.id))
    if membership is None:
        db.add(UserRole(user_id=user.id, role_id=role.id))

    permission = await db.scalar(select(RolePermission).where(
        RolePermission.role_id == role.id, RolePermission.permission_code == "*"))
    if permission is None:
        db.add(RolePermission(role_id=role.id, permission_code="*"))

    existing = list(await db.scalars(select(Agent).where(
        Agent.tenant_id == tenant.id, Agent.owner_user_id == user.id,
        Agent.agent_code == "personal-default").limit(2)))
    if len(existing) > 1:
        raise BootstrapError("Multiple default agents exist; resolve duplicates before bootstrap")
    if not existing:
        db.add(Agent(
            tenant_id=tenant.id, owner_user_id=user.id,
            agent_code="personal-default", agent_name="个人助理", agent_type="personal",
            system_prompt="你是一个可靠的个人智能助理，擅长知识整理、分析、规划和执行建议。",
        ))
    await db.flush()
    return tenant.tenant_code, user.username


async def main():
    async with SessionLocal() as db:
        async with db.begin():
            tenant_code, username = await initialize_admin(db, settings)
    print(f"Bootstrap complete: tenant={tenant_code}, user={username}")
    print("Existing passwords and account status are preserved; manage credentials securely.")


if __name__ == "__main__":
    asyncio.run(main())
