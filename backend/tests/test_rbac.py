"""Day 6: exercise real HTTP route authorization and scoped ORM queries."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Integer, MetaData, event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.base import Base
from app.models.identity import Tenant, User, Role, UserRole
from app.models.advanced import RolePermission, AuditLog
from app.models.agent import Agent, Conversation, Message
from app.models.task import Task, Approval
from app.security.rbac import has_permissions
from app.core.dependencies import require_permissions
from app.api.routes import conversations


def bearer(user_id, tenant_id, code, roles=None):
    token = create_access_token(str(user_id), tenant_id, code, roles or [])
    return {"Authorization": "Bearer " + token}


@pytest_asyncio.fixture
async def env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # Copy metadata; SQLite needs INTEGER PK for identity/autoincrement.
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        copied = table.to_metadata(metadata)
        if "id" in copied.c:
            copied.c.id.type = Integer()
    async with engine.begin() as connection:
        await connection.run_sync(metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async with sessions() as db:
        a = Tenant(tenant_code="tenant-a", name="A")
        b = Tenant(tenant_code="tenant-b", name="B")
        db.add_all([a, b])
        await db.flush()
        admin = User(tenant_id=a.id, username="admin", password_hash="unused")
        member = User(tenant_id=a.id, username="member", password_hash="unused")
        other = User(tenant_id=a.id, username="other", password_hash="unused")
        foreign = User(tenant_id=b.id, username="foreign", password_hash="unused")
        db.add_all([admin, member, other, foreign])
        await db.flush()
        radmin = Role(tenant_id=a.id, role_code="admin", role_name="Admin")
        rforeign = Role(tenant_id=b.id, role_code="admin", role_name="Foreign admin")
        db.add_all([radmin, rforeign])
        await db.flush()
        db.add_all([
            UserRole(user_id=admin.id, role_id=radmin.id),
            UserRole(user_id=foreign.id, role_id=rforeign.id),
            # Legacy/corrupted cross-tenant membership must not grant privileges.
            UserRole(user_id=member.id, role_id=rforeign.id),
            RolePermission(role_id=radmin.id, permission_code="*"),
            RolePermission(role_id=rforeign.id, permission_code="*"),
        ])
        agents = [
            Agent(tenant_id=a.id, owner_user_id=member.id, agent_code="mine", agent_name="Mine"),
            Agent(tenant_id=a.id, owner_user_id=other.id, agent_code="other", agent_name="Other"),
            Agent(tenant_id=b.id, owner_user_id=foreign.id, agent_code="foreign", agent_name="Foreign"),
        ]
        db.add_all(agents)
        await db.flush()
        conv = Conversation(tenant_id=a.id, user_id=member.id, agent_id=agents[0].id, title="Mine")
        db.add(conv)
        task = Task(tenant_id=a.id, user_id=member.id, task_name="Request")
        db.add(task)
        await db.flush()
        approval = Approval(tenant_id=a.id, user_id=member.id, task_id=task.id,
                            action_name="test", action_payload={}, risk_level="L3")
        db.add(approval)
        await db.commit()
        data = SimpleNamespace(
            sessions=sessions, admin=bearer(admin.id, a.id, a.tenant_code, ["admin"]),
            member=bearer(member.id, a.id, a.tenant_code, ["admin"]),  # fake stale role claim
            foreign=bearer(foreign.id, b.id, b.tenant_code, ["admin"]),
            other=bearer(other.id, a.id, a.tenant_code), member_id=member.id,
            other_id=other.id, admin_id=admin.id, foreign_id=foreign.id,
            tenant_id=a.id, foreign_tenant_id=b.id, admin_role_id=radmin.id,
            foreign_role_id=rforeign.id, own_agent=agents[0].id, other_agent=agents[1].id,
            foreign_agent=agents[2].id, conv_id=conv.id, approval_id=approval.id,
        )

    async def override_db():
        async with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            data.client = client
            yield data
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


BASE = "/api/v1"
AC = BASE + "/access-control"


async def call(env, method, path, *, headers=None, **kwargs):
    return await env.client.request(method, path, headers=headers or env.admin, **kwargs)


async def grant(env, role_id, code):
    response = await call(env, "POST", AC + "/role-permissions",
                          json={"role_id": role_id, "permission_code": code})
    assert response.status_code == 200, response.text


async def role_for(env, codes, *, user_id=None, code="member-role"):
    response = await call(env, "POST", AC + "/roles", json={"role_code": code, "role_name": code})
    assert response.status_code == 201, response.text
    role_id = response.json()["id"]
    for permission in codes:
        await grant(env, role_id, permission)
    response = await call(env, "POST", AC + f"/users/{user_id or env.member_id}/roles/{role_id}")
    assert response.status_code == 200, response.text
    return role_id


@pytest.mark.parametrize("granted,required,expected", [
    ([], ("agent.read",), False),
    (["agent.read"], ("agent.read",), True),
    (["agent.read"], ("agent.read", "agent.execute"), False),
    (["*"], ("agent.read", "agent.execute"), True),
    (["agent.*"], ("agent.read",), False),
    (["*"], ("unknown.permission",), False),
    (["*"], (), False),
])
def test_permission_catalog(granted, required, expected):
    assert has_permissions(granted, *required) is expected


def test_unknown_route_permission_fails_at_definition():
    with pytest.raises(ValueError):
        require_permissions("agent.typo")


@pytest.mark.asyncio
async def test_ordinary_user_cannot_access_any_business_endpoint_without_permission(env):
    # Exercise the deployed application through HTTP, with real JWT and DB
    # dependencies; body validation may be reached only after authorization.
    import re
    public = {"/health", "/ready", BASE + "/metrics", BASE + "/auth/login", BASE + "/auth/me"}
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if path in public:
            continue
        path = re.sub(r"\{[^}]+\}", "1", path)
        for method in operations:
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            kwargs = {"json": {}} if method in {"post", "put", "patch"} else {}
            response = await call(env, method.upper(), path, headers=env.member, **kwargs)
            assert response.status_code == 403, (method, path, response.status_code, response.text)
            checked += 1
    assert checked >= 45
    unauthenticated = await env.client.get(BASE + "/agents")
    assert unauthenticated.status_code == 401
    # The other tenant admin-role membership and token role claim were ignored.
    me = await call(env, "GET", BASE + "/auth/me", headers=env.member)
    assert me.status_code == 200 and me.json()["permissions"] == [] and me.json()["roles"] == []


@pytest.mark.asyncio
async def test_role_lifecycle_and_live_permission_revocation(env):
    role = await role_for(env, ["agent.read"])
    r = await call(env, "GET", BASE + "/agents", headers=env.member)
    assert r.status_code == 200
    assert [x["id"] for x in r.json()] == [env.own_agent]
    body = {"agent_code": "second", "agent_name": "Second"}
    assert (await call(env, "POST", BASE + "/agents", headers=env.member, json=body)).status_code == 403
    await grant(env, role, "agent.create")
    await grant(env, role, "agent.create")  # repeated request is idempotent
    assert (await call(env, "POST", BASE + "/agents", headers=env.member, json=body)).status_code == 200
    grants = (await call(env, "GET", AC + "/role-permissions")).json()
    ids = [x["id"] for x in grants if x["role_id"] == role and x["permission_code"] == "agent.create"]
    assert len(ids) == 1
    assert (await call(env, "DELETE", AC + f"/role-permissions/{ids[0]}")).status_code == 200
    assert (await call(env, "POST", BASE + "/agents", headers=env.member, json=body)).status_code == 403
    assert (await call(env, "DELETE", AC + f"/users/{env.member_id}/roles/{role}")).status_code == 200
    assert (await call(env, "GET", BASE + "/agents", headers=env.member)).status_code == 403
    async with env.sessions() as db:
        actions = list(await db.scalars(select(AuditLog.action).where(AuditLog.tenant_id == env.tenant_id)))
    assert {"rbac.role.create", "rbac.role.assign", "rbac.permission.grant",
            "rbac.permission.revoke", "rbac.role.revoke"}.issubset(actions)


@pytest.mark.asyncio
async def test_admin_management_is_tenant_scoped_and_rejects_privilege_escalation(env):
    role = await role_for(env, ["rbac.manage", "rbac.read", "approval.decide"])
    assert (await call(env, "GET", AC + "/roles", headers=env.member)).status_code == 403
    assert (await call(env, "POST", AC + "/roles", headers=env.member,
                       json={"role_code": "bad-role", "role_name": "Bad"})).status_code == 403
    assert (await call(env, "POST", AC + f"/users/{env.member_id}/roles/{env.admin_role_id}")).status_code == 403
    assert (await call(env, "POST", AC + f"/users/{env.foreign_id}/roles/{role}")).status_code == 404
    assert (await call(env, "POST", AC + f"/users/{env.member_id}/roles/{env.foreign_role_id}")).status_code == 404
    assert (await call(env, "GET", AC + f"/users/{env.foreign_id}/roles")).status_code == 404
    for invalid in ("*", "agent.*", "agent.unknown"):
        assert (await call(env, "POST", AC + "/role-permissions",
                           json={"role_id": role, "permission_code": invalid})).status_code == 422
    assert (await call(env, "POST", AC + "/role-permissions",
                       json={"role_id": env.foreign_role_id, "permission_code": "agent.read"})).status_code == 404
    assert (await call(env, "POST", AC + "/roles",
                       json={"role_code": "admin", "role_name": "Admin"})).status_code == 403
    assert (await call(env, "POST", AC + "/roles",
                       json={"role_code": "member-role", "role_name": "Duplicate"})).status_code == 409
    permissions = (await call(env, "GET", AC + "/role-permissions")).json()
    wildcard = next(x["id"] for x in permissions if x["role_id"] == env.admin_role_id and x["permission_code"] == "*")
    assert (await call(env, "DELETE", AC + f"/role-permissions/{wildcard}")).status_code == 403
    roles = (await call(env, "GET", AC + "/roles")).json()
    assert env.foreign_role_id not in [x["id"] for x in roles]
    users = (await call(env, "GET", AC + "/users")).json()
    assert env.foreign_id not in [x["id"] for x in users]
    assert all("password_hash" not in x for x in users)


@pytest.mark.asyncio
async def test_execution_and_resource_scope_are_separate(env):
    await role_for(env, ["agent.execute", "agent.read", "conversation.read"])
    for agent in (env.other_agent, env.foreign_agent):
        assert (await call(env, "POST", BASE + f"/agents/{agent}/run",
                           headers=env.member, json={"input_text": "Test"})).status_code == 404
    # Even '*' does not grant access to resources owned by another user.
    assert (await call(env, "POST", BASE + f"/agents/{env.own_agent}/run",
                       json={"input_text": "Test"})).status_code == 404
    assert (await call(env, "GET", BASE + f"/conversations/{env.conv_id}/messages")).status_code == 404
    assert (await call(env, "GET", BASE + f"/conversations/{env.conv_id}/messages",
                       headers=env.foreign)).status_code == 404


@pytest.mark.asyncio
async def test_approval_decision_requires_permission_and_admin_role(env):
    await role_for(env, ["approval.read", "approval.decide"])
    r = await call(env, "GET", BASE + "/approvals", headers=env.member)
    assert r.status_code == 200 and r.json()[0]["id"] == env.approval_id
    path = BASE + f"/approvals/{env.approval_id}/approve"
    assert (await call(env, "POST", path, headers=env.member, json={})).status_code == 403
    assert (await call(env, "POST", path, headers=env.foreign, json={})).status_code == 404
    assert (await call(env, "POST", path, json={})).status_code == 200


@pytest.mark.asyncio
async def test_acl_configuration_does_not_bypass_private_resource_boundary(env):
    await role_for(env, ["acl.write", "acl.read", "agent.execute"])
    request = {"subject_user_id": env.foreign_id, "resource_type": "agent",
               "resource_id": str(env.own_agent), "permission": "read"}
    assert (await call(env, "POST", AC + "/acl", headers=env.member, json=request)).status_code == 404
    request["subject_user_id"] = env.other_id
    request["resource_id"] = str(env.other_agent)
    assert (await call(env, "POST", AC + "/acl", headers=env.member, json=request)).status_code == 404
    request["resource_id"] = str(env.own_agent)
    r = await call(env, "POST", AC + "/acl", headers=env.member, json=request)
    assert r.status_code == 200 and r.json()["sharing_active"] is False
    await role_for(env, ["agent.execute", "agent.read"], user_id=env.other_id, code="other-role")
    assert (await call(env, "POST", BASE + f"/agents/{env.own_agent}/run", headers=env.other,
                       json={"input_text": "Test"})).status_code == 404
    own_acls = (await call(env, "GET", AC + "/acl", headers=env.member)).json()
    assert len(own_acls) == 1
    assert (await call(env, "DELETE", AC + f"/acl/{own_acls[0]['id']}", headers=env.member)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_chat_cannot_bypass_memory_permissions(env, monkeypatch, stream):
    role = await role_for(env, ["conversation.write", "conversation.read", "agent.execute"])
    read = AsyncMock(return_value=[])
    write = AsyncMock(return_value=None)
    monkeypatch.setattr(conversations.memory_service, "search", read)
    monkeypatch.setattr(conversations.memory_service, "extract_from_conversation", write)
    monkeypatch.setattr(conversations, "SessionLocal", env.sessions)

    from app.agents import graph
    from langchain_core.messages import AIMessageChunk

    class FakeGraph:
        async def ainvoke(self, *args, **kwargs):
            return {"final_result": "answer", "execution_status": "completed"}

        async def astream(self, *args, **kwargs):
            yield "messages", (AIMessageChunk(content="answer"), {"langgraph_node": "response"})
            yield "updates", {"response": {"final_result": "answer", "execution_status": "completed"}}

    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=FakeGraph()))
    path = BASE + f"/conversations/{env.conv_id}/" + ("stream" if stream else "messages")
    response = await call(env, "POST", path, headers=env.member, json={"content": "test"})
    assert response.status_code == 200
    if stream:
        assert "event: completed" in response.text
    read.assert_not_awaited()
    write.assert_not_awaited()
    await grant(env, role, "memory.read")
    await grant(env, role, "memory.write")
    response = await call(env, "POST", path, headers=env.member, json={"content": "test"})
    assert response.status_code == 200
    read.assert_awaited_once()
    write.assert_awaited_once()


@pytest.mark.asyncio
async def test_conversation_creation_cannot_bypass_agent_creation_permission(env):
    await role_for(env, ["agent.read", "conversation.create"])
    response = await call(env, "POST", BASE + "/conversations", headers=env.member)
    assert response.status_code == 403
    response = await call(env, "POST", BASE + f"/conversations?agent_id={env.own_agent}", headers=env.member)
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_queued_task_rechecks_grants_and_agent_ownership(env, monkeypatch):
    from app.core import database
    from app.agents import graph
    from app.tasks.jobs import _execute_agent_task
    from app.models.task import TaskEvent

    monkeypatch.setattr(database, "SessionLocal", env.sessions)
    fake_graph = SimpleNamespace(ainvoke=AsyncMock(return_value={"final_result": "ok", "execution_status": "completed"}))
    lookup = AsyncMock(return_value=fake_graph)
    monkeypatch.setattr(graph, "get_agent_graph", lookup)
    role = await role_for(env, ["task.create", "agent.execute"])
    async with env.sessions() as db:
        tasks = [
            Task(tenant_id=env.tenant_id, user_id=env.member_id, task_name="Allowed", agent_id=env.own_agent),
            Task(tenant_id=env.tenant_id, user_id=env.member_id, task_name="Foreign", agent_id=env.foreign_agent),
            Task(tenant_id=env.tenant_id, user_id=env.member_id, task_name="Revoked", agent_id=env.own_agent),
        ]
        db.add_all(tasks)
        await db.commit()
        allowed, foreign, revoked = [x.id for x in tasks]

    assert (await _execute_agent_task(allowed))["status"] == "completed"
    assert (await _execute_agent_task(foreign))["reason"] == "authorization_denied"
    # Revoke AFTER the database task was created, BEFORE worker execution.
    grants = (await call(env, "GET", AC + "/role-permissions")).json()
    permission_id = next(x["id"] for x in grants if x["role_id"] == role and x["permission_code"] == "agent.execute")
    assert (await call(env, "DELETE", AC + f"/role-permissions/{permission_id}")).status_code == 200
    assert (await _execute_agent_task(revoked))["reason"] == "authorization_denied"
    lookup.assert_awaited_once()
    fake_graph.ainvoke.assert_awaited_once()
    async with env.sessions() as db:
        task = await db.get(Task, revoked)
        assert task.status == "failed" and task.retry_count == 0
        events = list(await db.scalars(select(TaskEvent.event_type).where(TaskEvent.task_id == revoked)))
        assert events == ["authorization_denied"]


@pytest.mark.asyncio
async def test_scheduler_skips_due_rules_without_live_grants(env, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.core import database
    from app.models.advanced import Automation
    from app.tasks import jobs

    monkeypatch.setattr(database, "SessionLocal", env.sessions)
    enqueue_ids = []
    monkeypatch.setattr(jobs.execute_agent_task, "delay", enqueue_ids.append)
    await role_for(env, ["automation.write", "task.create", "agent.execute"])
    now = datetime.now(timezone.utc)
    async with env.sessions() as db:
        rules = [
            Automation(tenant_id=env.tenant_id, user_id=env.member_id, name="Allowed",
                       interval_seconds=60, next_run_at=now-timedelta(seconds=5)),
            Automation(tenant_id=env.tenant_id, user_id=env.other_id, name="Denied",
                       interval_seconds=60, next_run_at=now-timedelta(seconds=5)),
        ]
        db.add_all(rules)
        await db.commit()
        allowed, denied = [x.id for x in rules]
    result = await jobs._dispatch_due_automations()
    assert result["dispatched"] == 1 and len(enqueue_ids) == 1
    async with env.sessions() as db:
        task = await db.get(Task, enqueue_ids[0])
        assert task.user_id == env.member_id and task.task_type == "automation"
        allowed_rule = await db.get(Automation, allowed)
        denied_rule = await db.get(Automation, denied)
        assert allowed_rule.last_run_at is not None
        assert denied_rule.last_run_at is None and denied_rule.enabled
        assert denied_rule.next_run_at.replace(tzinfo=timezone.utc) > now
        assert await db.scalar(select(AuditLog.id).where(
            AuditLog.action == "automation.authorization_denied",
            AuditLog.resource_id == str(denied)
        )) is not None


@pytest.mark.asyncio
async def test_worker_rejects_empty_runtime_result_and_clears_error_after_retry(env, monkeypatch):
    from app.core import database
    from app.agents import graph
    from app.agents.runtime import RuntimeExecutionError
    from app.tasks.jobs import _execute_agent_task
    from app.models.task import TaskEvent

    monkeypatch.setattr(database, "SessionLocal", env.sessions)
    fake = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        {"execution_status": "completed", "final_result": "  "},
        {"execution_status": "completed", "final_result": "answer"},
    ]))
    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=fake))
    await role_for(env, ["task.create", "agent.execute"])
    async with env.sessions() as db:
        task = Task(tenant_id=env.tenant_id, user_id=env.member_id, task_name="Run",
                    agent_id=env.own_agent)
        db.add(task)
        await db.commit()
        task_id = task.id
    with pytest.raises(RuntimeExecutionError, match="empty_answer"):
        await _execute_agent_task(task_id)
    async with env.sessions() as db:
        task = await db.get(Task, task_id)
        assert task.status == "failed" and task.result_data == {}
        assert task.retry_count == 1 and "empty_answer" in task.error_message
    assert (await _execute_agent_task(task_id))["status"] == "completed"
    async with env.sessions() as db:
        task = await db.get(Task, task_id)
        assert task.error_message is None and task.result_data == {"answer": "answer"}
        events = list(await db.scalars(select(TaskEvent.event_type).where(
            TaskEvent.task_id == task_id).order_by(TaskEvent.id)))
        assert events == ["started", "failed", "started", "completed"]
    assert fake.ainvoke.await_count == 2
    assert fake.ainvoke.await_args.args[0]["task_id"] == task_id
    assert fake.ainvoke.await_args.args[0]["conversation_id"] is None


@pytest.mark.asyncio
async def test_legacy_turn_uses_runtime_without_bypassing_auth(env, monkeypatch):
    from fastapi import HTTPException
    from app.agents import graph
    from app.core.dependencies import load_user_context
    from app.services.agent_service import run_turn

    fake = SimpleNamespace(ainvoke=AsyncMock(return_value={
        "execution_status": "completed", "final_result": "legacy answer",
    }))
    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=fake))
    async with env.sessions() as db:
        conv = await db.get(Conversation, env.conv_id)
        member = await load_user_context(db, env.tenant_id, env.member_id)
        with pytest.raises(HTTPException) as exc:
            await run_turn(db, member, conv, "denied")
        assert exc.value.status_code == 403
    await role_for(env, ["conversation.write", "agent.execute"])
    async with env.sessions() as db:
        conv = await db.get(Conversation, env.conv_id)
        foreign = await load_user_context(db, env.foreign_tenant_id, env.foreign_id)
        with pytest.raises(HTTPException) as exc:
            await run_turn(db, foreign, conv, "denied")
        assert exc.value.status_code == 404
        fake.ainvoke.assert_not_awaited()
        member = await load_user_context(db, env.tenant_id, env.member_id)
        assert await run_turn(db, member, conv, "legacy input") == "legacy answer"
        fake.ainvoke.assert_awaited_once()
        rows = list(await db.scalars(select(Message).where(
            Message.conversation_id == env.conv_id).order_by(Message.id)))
        assert [(m.role, m.content) for m in rows] == [
            ("user", "legacy input"), ("assistant", "legacy answer"),
        ]


@pytest.mark.asyncio
async def test_sse_partial_answer_is_not_persisted(env, monkeypatch):
    from app.agents import graph
    from langchain_core.messages import AIMessageChunk

    await role_for(env, ["conversation.write", "agent.execute", "conversation.read"])
    monkeypatch.setattr(conversations, "SessionLocal", env.sessions)

    class PartialGraph:
        async def astream(self, *args, **kwargs):
            yield "messages", (AIMessageChunk(content="partial"), {"langgraph_node": "response"})
            raise RuntimeError("private-provider-body")

    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=PartialGraph()))
    path = BASE + f"/conversations/{env.conv_id}"
    response = await call(env, "POST", path + "/stream", headers=env.member,
                          json={"content": "question", "enable_memory": False})
    assert response.status_code == 200
    assert "event: token" in response.text and "event: error" in response.text
    assert "event: done" in response.text and "event: completed" not in response.text
    assert "private-provider-body" not in response.text
    history = (await call(env, "GET", path + "/messages", headers=env.member)).json()
    assert [(m["role"], m["content"]) for m in history] == [("user", "question")]


@pytest.mark.asyncio
async def test_day17_skill_discovery_and_execution(env):
    path = BASE + "/skills"
    payload = {"skill_code": "short_text", "skill_name": "短文统计",
               "handler_key": "text_statistics",
               "input_schema": {"properties": {"text": {"maxLength": 5}}}}
    assert (await env.client.get(path)).status_code == 401
    assert (await call(env, "GET", path, headers=env.member)).status_code == 403
    role = await role_for(env, ["skill.read"])
    assert (await call(env, "POST", path + "/register", headers=env.member, json=payload)).status_code == 403
    for key, value, status in [("handler_key", "unknown", 422), ("skill_code", "current_datetime", 409),
                               ("input_schema", {"$ref": "https://example.invalid/schema"}, 422)]:
        assert (await call(env, "POST", path + "/register", json={**payload, key: value})).status_code == status
    assert (await call(env, "POST", path + "/register", json=payload)).status_code == 200
    assert (await call(env, "POST", path + "/register", json=payload)).status_code == 409
    detail = path + "/short_text"
    items = (await call(env, "GET", path, headers=env.member)).json()
    info = (await call(env, "GET", detail, headers=env.member)).json()
    assert info in items and not info["builtin"] and "handler_key" not in info
    assert info["input_schema"]["properties"]["text"]["maxLength"] == 5
    assert info["input_schema"]["required"] == ["text"]
    assert (await call(env, "GET", detail, headers=env.foreign)).status_code == 404
    execute = detail + "/execute"
    data = {"arguments": {"text": "A B"}}
    assert (await call(env, "POST", execute, headers=env.foreign, json=data)).status_code == 404
    assert (await call(env, "POST", execute, headers=env.member, json=data)).status_code == 403
    await grant(env, role, "skill.execute")
    result = await call(env, "POST", execute, headers=env.member, json=data)
    assert result.json() == {"tool": "short_text", "result": {"words": 2, "lines": 1, "characters": 3}}
    for args in [{}, {"text": 7}, {"text": "private-long-text"}, {"text": "ok", "x": 1}]:
        response = await call(env, "POST", execute, json={"arguments": args})
        assert response.status_code == 422 and "private-long-text" not in response.text
    clock = path + "/current_datetime/execute"
    assert (await call(env, "POST", clock, json={})).json()["result"]["timezone"] == "UTC"
    assert (await call(env, "POST", clock, json={"arguments": {"timezone_name": "Unknown/Zone"}})).status_code == 422
