import asyncio
from sqlalchemy import select
from app.core.database import SessionLocal
from app.core.config import settings
from app.models.identity import Role, UserRole
from app.repositories import identity_repository as identity_repo
from app.services import identity_service
from app.models.advanced import RolePermission
from app.models.agent import Agent

async def main():
    async with SessionLocal() as db:
        tenant = await identity_repo.get_tenant_by_code(db, settings.default_tenant_code)
        if tenant is None:
            tenant = await identity_service.create_tenant(
                db, tenant_code=settings.default_tenant_code, name="Demo Tenant"
            )
        user = await identity_repo.get_user_by_username(
            db, tenant.id, settings.default_admin_username
        )
        if user is None:
            user = await identity_service.create_user(
                db,
                tenant_id=tenant.id,
                username=settings.default_admin_username,
                email=settings.default_admin_email,
                nickname="系统管理员",
                password=settings.default_admin_password,
            )
        role = await db.scalar(select(Role).where(
            Role.tenant_id == tenant.id, Role.role_code == "admin"))
        if not role:
            role = Role(tenant_id=tenant.id, role_code="admin", role_name="管理员")
            db.add(role)
            await db.flush()
        membership = await db.scalar(select(UserRole).where(
            UserRole.user_id == user.id, UserRole.role_id == role.id))
        if not membership:
            db.add(UserRole(user_id=user.id, role_id=role.id))
        admin_permission = await db.scalar(select(RolePermission).where(
            RolePermission.role_id == role.id, RolePermission.permission_code == "*"))
        if not admin_permission:
            db.add(RolePermission(role_id=role.id, permission_code="*"))
        agent = await db.scalar(select(Agent).where(
            Agent.tenant_id == tenant.id, Agent.owner_user_id == user.id,
            Agent.agent_code == "personal-default"))
        if not agent:
            db.add(Agent(tenant_id=tenant.id, owner_user_id=user.id,
                agent_code="personal-default", agent_name="个人助理", agent_type="personal",
                system_prompt="你是一个可靠的个人智能助理，擅长知识整理、分析、规划和执行建议。"))
        await db.commit()
        print(f"Bootstrap complete: tenant={tenant.tenant_code}, user={user.username}")
        print("请通过环境变量设置管理员密码；首次登录后请立即修改。")

if __name__ == "__main__":
    asyncio.run(main())
