"""Exercise real async ORM queries and service rules in isolated SQLite.

PostgreSQL uses BIGINT identity columns; only the test schema copies use
SQLite INTEGER primary keys, which permit automatic rowid assignment.
"""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import Integer, MetaData, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.security import verify_password
from app.models.advanced import RolePermission
from app.models.agent import Agent
from app.models.identity import Role, Tenant, User, UserRole
from app.repositories import identity_repository as repo
from app.services import identity_service as service
from app.services.auth_service import login
from scripts import bootstrap_admin

PASSWORD = "TestPassword123!"


@pytest_asyncio.fixture
async def sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    metadata = MetaData()
    for model in (Tenant, User, Role, UserRole, RolePermission, Agent):
        table = model.__table__.to_metadata(metadata)
        table.c.id.type = Integer()
    try:
        async with engine.begin() as connection:
            await connection.run_sync(metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def make_tenant(db, code="company-a"):
    return await service.create_tenant(db, tenant_code=code, name=code)


async def make_user(db, tenant_id, username="alice"):
    return await service.create_user(
        db, tenant_id=tenant_id, username=username, password=PASSWORD
    )


@pytest.mark.asyncio
async def test_create_and_read_tenant(sessions):
    async with sessions() as db:
        tenant = await make_tenant(db)
        assert tenant.id is not None
        assert tenant.status == "active"
        renamed = await service.rename_tenant(db, tenant_id=tenant.id, name="New name")
        await db.commit()
        assert renamed.name == "New name"
    async with sessions() as db:
        assert (await repo.get_tenant_by_code(db, "company-a")).name == "New name"


@pytest.mark.asyncio
async def test_duplicate_tenant_code_rejected(sessions):
    async with sessions() as db:
        await make_tenant(db)
        with pytest.raises(service.IdentityConflictError):
            await make_tenant(db)


@pytest.mark.asyncio
async def test_create_user_hashes_password_and_links_tenant(sessions):
    async with sessions() as db:
        tenant = await make_tenant(db)
        user = await make_user(db, tenant.id)
        assert user.tenant_id == tenant.id
        assert user.is_active is True
        assert user.password_hash != PASSWORD
        assert verify_password(PASSWORD, user.password_hash)
        assert not verify_password("wrong-password", user.password_hash)
        await db.commit()
        user_id, tenant_id = user.id, tenant.id
    async with sessions() as db:
        assert (await service.get_user(db, tenant_id=tenant_id, user_id=user_id)).username == "alice"


@pytest.mark.asyncio
async def test_username_unique_within_tenant_but_not_between_tenants(sessions):
    async with sessions() as db:
        a = await make_tenant(db)
        b = await make_tenant(db, "company-b")
        alice_a = await make_user(db, a.id)
        alice_b = await make_user(db, b.id)
        assert alice_a.id != alice_b.id
        with pytest.raises(service.IdentityConflictError):
            await make_user(db, a.id)


@pytest.mark.asyncio
async def test_tenant_scoped_reads_and_pagination(sessions):
    async with sessions() as db:
        a = await make_tenant(db)
        b = await make_tenant(db, "company-b")
        alice = await make_user(db, a.id)
        bob = await make_user(db, a.id, "bob")
        other = await make_user(db, b.id)
        assert await repo.get_user_by_id(db, a.id, other.id) is None
        assert await repo.get_user_by_username(db, b.id, "bob") is None
        assert [u.id for u in await service.list_users(db, tenant_id=a.id)] == [alice.id, bob.id]
        assert [u.id for u in await service.list_users(db, tenant_id=a.id, offset=1, limit=1)] == [bob.id]
        with pytest.raises(service.IdentityValidationError):
            await service.list_users(db, tenant_id=a.id, limit=101)


@pytest.mark.asyncio
async def test_user_creation_requires_active_tenant(sessions):
    async with sessions() as db:
        with pytest.raises(service.IdentityNotFoundError):
            await make_user(db, 999)
        tenant = await make_tenant(db)
        tenant.status = "inactive"
        await db.flush()
        with pytest.raises(service.IdentityNotFoundError):
            await make_user(db, tenant.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("password", ["short", "汉" * 25, "abc\x00defgh"])
async def test_password_invalid_input_rejected(sessions, password):
    async with sessions() as db:
        tenant = await make_tenant(db)
        with pytest.raises(service.IdentityValidationError):
            await service.create_user(
                db, tenant_id=tenant.id, username="alice", password=password
            )
        assert await repo.get_user_by_username(db, tenant.id, "alice") is None


@pytest.mark.asyncio
async def test_user_activation_cannot_modify_other_tenants(sessions):
    async with sessions() as db:
        a = await make_tenant(db)
        b = await make_tenant(db, "company-b")
        user = await make_user(db, a.id)
        with pytest.raises(service.IdentityNotFoundError):
            await service.set_user_active(
                db, tenant_id=b.id, user_id=user.id, is_active=False
            )
        assert user.is_active is True
        await service.set_user_active(
            db, tenant_id=a.id, user_id=user.id, is_active=False
        )
        assert user.is_active is False
        assert await repo.get_user_by_id(db, a.id, user.id) is not None
        await service.set_user_active(
            db, tenant_id=a.id, user_id=user.id, is_active=True
        )
        assert user.is_active is True


@pytest.mark.asyncio
async def test_caller_can_rollback_all_identity_changes(sessions):
    async with sessions() as db:
        tenant = await make_tenant(db)
        await make_user(db, tenant.id)
        await db.rollback()
    async with sessions() as db:
        assert await repo.get_tenant_by_code(db, "company-a") is None
        assert await db.scalar(select(func.count()).select_from(User)) == 0


@pytest.mark.asyncio
async def test_database_unique_constraint_is_final_guard(sessions):
    async with sessions() as db:
        tenant = await make_tenant(db)
        user = await make_user(db, tenant.id)
        db.add(User(tenant_id=tenant.id, username=user.username, password_hash="unused"))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()


@pytest.mark.asyncio
async def test_login_reuses_identity_lookup_and_keeps_role_scope(sessions):
    async with sessions() as db:
        a = await make_tenant(db)
        b = await make_tenant(db, "company-b")
        user = await make_user(db, a.id)
        role = Role(tenant_id=a.id, role_code="user", role_name="Member")
        wrong_role = Role(tenant_id=b.id, role_code="admin", role_name="Admin")
        db.add_all([role, wrong_role])
        await db.flush()
        db.add_all([UserRole(user_id=user.id, role_id=role.id),
                    UserRole(user_id=user.id, role_id=wrong_role.id)])
        await db.flush()
        result = await login(db, a.tenant_code, user.username, PASSWORD)
        assert result["user"]["roles"] == ["user"]
        assert result["user"]["tenant_id"] == a.id
        assert "password_hash" not in result["user"]
        with pytest.raises(HTTPException) as exc:
            await login(db, b.tenant_code, user.username, PASSWORD)
        assert exc.value.status_code == 401
        await service.set_user_active(db, tenant_id=a.id, user_id=user.id, is_active=False)
        with pytest.raises(HTTPException) as exc:
            await login(db, a.tenant_code, user.username, PASSWORD)
        assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_bootstrap_is_repeatable_and_keeps_existing_password(sessions, monkeypatch):
    monkeypatch.setattr(bootstrap_admin, "SessionLocal", sessions)
    config = SimpleNamespace(
        default_tenant_code="company-a",
        default_admin_username="admin",
        default_admin_email="admin@example.com",
        default_admin_password=PASSWORD,
    )
    monkeypatch.setattr(bootstrap_admin, "settings", config)
    await bootstrap_admin.main()
    async with sessions() as db:
        tenant = await repo.get_tenant_by_code(db, config.default_tenant_code)
        user = await repo.get_user_by_username(db, tenant.id, config.default_admin_username)
        original_hash = user.password_hash
    config.default_admin_password = "ChangedPassword123!"
    await bootstrap_admin.main()
    async with sessions() as db:
        for model in (Tenant, User, Role, UserRole, RolePermission, Agent):
            assert await db.scalar(select(func.count()).select_from(model)) == 1
        tenant = await repo.get_tenant_by_code(db, config.default_tenant_code)
        user = await repo.get_user_by_username(db, tenant.id, config.default_admin_username)
        assert user.password_hash == original_hash


@pytest_asyncio.fixture
async def auth_client(sessions):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.api.routes.auth import router
    from app.core.database import get_db

    application = FastAPI()
    application.include_router(router, prefix="/api/v1")

    async def override_db():
        async with sessions() as db:
            yield db

    application.dependency_overrides[get_db] = override_db
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        yield client


@pytest.mark.asyncio
async def test_auth_http_login_and_me(sessions, auth_client):
    async with sessions() as db:
        tenant = await make_tenant(db)
        user = await make_user(db, tenant.id)
        role = Role(tenant_id=tenant.id, role_code="member", role_name="Member")
        db.add(role)
        await db.flush()
        db.add(UserRole(user_id=user.id, role_id=role.id))
        await db.commit()
        tenant_id, user_id = tenant.id, user.id

    response = await auth_client.post("/api/v1/auth/login", json={
        "tenant_code": "company-a", "username": "alice", "password": PASSWORD,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    assert body["user"] == {
        "id": user_id, "tenant_id": tenant_id, "tenant_code": "company-a",
        "username": "alice", "nickname": None, "roles": ["member"],
    }
    assert "password_hash" not in body["user"]
    headers = {"Authorization": "Bearer " + body["access_token"]}
    me = await auth_client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["roles"] == ["member"]


@pytest.mark.asyncio
async def test_login_failures_use_same_401_response(sessions, auth_client):
    async with sessions() as db:
        a = await make_tenant(db)
        b = await make_tenant(db, "company-b")
        b.status = "inactive"
        await make_user(db, a.id)
        inactive = await make_user(db, a.id, "disabled")
        inactive.is_active = False
        corrupted = await make_user(db, a.id, "corrupted")
        corrupted.password_hash = "invalid-hash"
        await db.commit()

    cases = [
        ("missing-tenant", "alice", PASSWORD),
        ("company-b", "alice", PASSWORD),
        ("company-a", "missing-user", PASSWORD),
        ("company-a", "alice", "wrong-password"),
        ("company-a", "disabled", PASSWORD),
        ("company-a", "corrupted", PASSWORD),
        ("company-a", "alice", "汉" * 25),
    ]
    for code, username, password in cases:
        response = await auth_client.post("/api/v1/auth/login", json={
            "tenant_code": code, "username": username, "password": password,
        })
        assert response.status_code == 401
        assert response.json() == {"detail": "租户、用户名或密码错误"}
        assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_existing_token_rechecks_database_identity_and_roles(sessions, auth_client):
    from app.core.security import create_access_token

    async with sessions() as db:
        a = await make_tenant(db)
        b = await make_tenant(db, "company-b")
        user = await make_user(db, a.id)
        await db.commit()
        a_id, b_id, user_id = a.id, b.id, user.id

    def headers(token):
        return {"Authorization": "Bearer " + token}

    token = create_access_token(str(user_id), a_id, "company-a", ["admin"])
    valid_headers = headers(token)

    # A signed role claim without a current DB membership must not grant a role.
    response = await auth_client.get("/api/v1/auth/me", headers=valid_headers)
    assert response.status_code == 200
    assert response.json()["roles"] == []

    # Wrong tenant binding and stale tenant code are rejected even if signed.
    for bad_token in (
        create_access_token(str(user_id), b_id, "company-b", []),
        create_access_token(str(user_id), a_id, "other-code", []),
        "invalid-token",
    ):
        response = await auth_client.get("/api/v1/auth/me", headers=headers(bad_token))
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"

    response = await auth_client.get("/api/v1/auth/me")
    assert response.status_code == 401

    async with sessions() as db:
        await service.set_user_active(db, tenant_id=a_id, user_id=user_id, is_active=False)
        await db.commit()
    assert (await auth_client.get("/api/v1/auth/me", headers=valid_headers)).status_code == 401

    async with sessions() as db:
        await service.set_user_active(db, tenant_id=a_id, user_id=user_id, is_active=True)
        tenant = await repo.get_tenant_by_id(db, a_id)
        tenant.status = "inactive"
        await db.commit()
    assert (await auth_client.get("/api/v1/auth/me", headers=valid_headers)).status_code == 401


@pytest.mark.asyncio
async def test_malformed_login_does_not_echo_password(auth_client):
    response = await auth_client.post("/api/v1/auth/login", json={
        "tenant_code": "company-a", "username": "alice", "password": "secret!",
    })
    assert response.status_code == 422
    assert "secret!" not in response.text
    assert response.json()["detail"][0]["loc"][-1] == "password"
