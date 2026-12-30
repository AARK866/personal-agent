"""Day 7 integration gate: actual API, JWT, ORM and LangGraph.

Only the database backend and external chat provider are substituted. The
SQLite database is recreated per test; never connect to the configured DB.
"""
import json
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from sqlalchemy import Integer, MetaData, event, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents import graph, nodes
from app.api.routes import conversations
from app.core.database import get_db
from app.main import app
from app.models.agent import Agent, Conversation, Message
from app.models.advanced import AuditLog, RolePermission
from app.models.base import Base
from app.models.identity import Role, Tenant, User, UserRole
from app.services.identity_service import create_user
from scripts.bootstrap_admin import BootstrapError, initialize_admin

PASSWORD = "Acceptance-Test123!"
BASE = "/api/v1"
AC = BASE + "/access-control"


def config(tenant="acceptance-a", **changes):
    return SimpleNamespace(**({
        "default_tenant_code": tenant,
        "default_admin_username": "admin",
        "default_admin_email": "admin@example.com",
        "default_admin_password": PASSWORD,
        "app_env": "local",
    } | changes))


@pytest_asyncio.fixture
async def env(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        if "id" in copy.c:
            copy.c.id.type = Integer()
    async with engine.begin() as connection:
        await connection.run_sync(metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def override_db():
        async with sessions() as db:
            try:
                yield db
            except Exception:
                await db.rollback()
                raise

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setattr(conversations, "SessionLocal", sessions)
    graph._compile_graph.cache_clear()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield SimpleNamespace(sessions=sessions, client=client)
    finally:
        graph._compile_graph.cache_clear()
        await engine.dispose()


async def seed(env, cfg=None):
    async with env.sessions.begin() as db:
        return await initialize_admin(db, cfg or config())


async def login(env, tenant="acceptance-a", username="admin"):
    response = await env.client.post(BASE + "/auth/login", json={
        "tenant_code": tenant, "username": username, "password": PASSWORD,
    })
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


async def count(db, model):
    return await db.scalar(select(func.count()).select_from(model))


@pytest.mark.asyncio
async def test_bootstrap_repairs_missing_records_preserves_existing_configuration(env):
    await seed(env)
    async with env.sessions.begin() as db:
        user = await db.scalar(select(User))
        original_hash = user.password_hash
        agent = await db.scalar(select(Agent))
        agent.system_prompt = "Custom prompt"
        membership = await db.scalar(select(UserRole))
        await db.delete(membership)
        await db.delete(await db.scalar(select(RolePermission)))
    await seed(env, config(default_admin_password="Not-The-Old-Password123!"))
    await seed(env)
    async with env.sessions() as db:
        for model in (Tenant, User, Role, UserRole, RolePermission, Agent):
            assert await count(db, model) == 1
        assert (await db.scalar(select(User))).password_hash == original_hash
        assert (await db.scalar(select(Agent))).system_prompt == "Custom prompt"
    headers = await login(env)
    me = await env.client.get(BASE + "/auth/me", headers=headers)
    assert me.json()["permissions"] == ["*"]


@pytest.mark.parametrize("disabled", ["tenant", "user"])
@pytest.mark.asyncio
async def test_bootstrap_never_reactivates_disabled_identity(env, disabled):
    await seed(env)
    async with env.sessions.begin() as db:
        if disabled == "tenant":
            (await db.scalar(select(Tenant))).status = "inactive"
        else:
            (await db.scalar(select(User))).is_active = False
        # Missing privilege must not be restored on disabled identity.
        await db.delete(await db.scalar(select(UserRole)))
    with pytest.raises(BootstrapError, match="inactive"):
        await seed(env)
    async with env.sessions() as db:
        assert await count(db, UserRole) == 0
        if disabled == "tenant":
            assert (await db.scalar(select(Tenant))).status == "inactive"
        else:
            assert not (await db.scalar(select(User))).is_active


@pytest.mark.asyncio
async def test_bootstrap_failure_rolls_back_new_tenant(env):
    with pytest.raises(BootstrapError, match="non-default"):
        await seed(env, config(app_env="production",
                               default_admin_password="ChangeThis-Immediately!"))
    async with env.sessions() as db:
        assert await count(db, Tenant) == 0
        assert await count(db, User) == 0


@pytest.mark.asyncio
async def test_bootstrap_duplicate_agent_failure_rolls_back_permission_repair(env):
    await seed(env)
    async with env.sessions.begin() as db:
        agent = await db.scalar(select(Agent))
        db.add(Agent(tenant_id=agent.tenant_id, owner_user_id=agent.owner_user_id,
                     agent_code="personal-default", agent_name="Duplicate"))
        await db.delete(await db.scalar(select(RolePermission)))
    with pytest.raises(BootstrapError, match="Multiple default agents"):
        await seed(env)
    async with env.sessions() as db:
        assert await count(db, RolePermission) == 0
        assert await count(db, Agent) == 2


@pytest.mark.asyncio
async def test_full_identity_lifecycle_and_tenant_isolation(env):
    await seed(env)
    await seed(env, config("acceptance-b"))
    async with env.sessions.begin() as db:
        tenant = await db.scalar(select(Tenant).where(Tenant.tenant_code == "acceptance-a"))
        member = await create_user(db, tenant_id=tenant.id, username="member", password=PASSWORD)
        member_id = member.id
    client = env.client
    admin = await login(env)
    foreign = await login(env, "acceptance-b")
    member = await login(env, username="member")

    assert (await client.get(BASE + "/agents")).status_code == 401
    assert (await client.get(BASE + "/agents", headers=member)).status_code == 403
    assert (await client.get(BASE + "/agents", headers=admin)).status_code == 200
    own_agents = (await client.get(BASE + "/agents", headers=admin)).json()
    foreign_agents = (await client.get(BASE + "/agents", headers=foreign)).json()
    assert len(own_agents) == len(foreign_agents) == 1
    assert own_agents[0]["id"] != foreign_agents[0]["id"]

    role = await client.post(AC + "/roles", headers=admin,
                             json={"role_code": "reader", "role_name": "Reader"})
    assert role.status_code == 201
    role_id = role.json()["id"]
    assert (await client.post(AC + "/role-permissions", headers=admin,
                              json={"role_id": role_id, "permission_code": "agent.read"})).status_code == 200
    assert (await client.post(f"{AC}/users/{member_id}/roles/{role_id}", headers=foreign)).status_code == 404
    assert (await client.post(f"{AC}/users/{member_id}/roles/{role_id}", headers=admin)).status_code == 200
    assert (await client.get(BASE + "/agents", headers=member)).json() == []
    assert (await client.post(BASE + "/agents", headers=member,
                              json={"agent_code": "denied", "agent_name": "Denied"})).status_code == 403
    assert (await client.delete(f"{AC}/users/{member_id}/roles/{role_id}", headers=admin)).status_code == 200
    assert (await client.get(BASE + "/agents", headers=member)).status_code == 403
    logs = (await client.get(BASE + "/audit-logs", headers=admin)).json()
    assert {"rbac.role.create", "rbac.permission.grant", "rbac.role.assign",
            "rbac.role.revoke"} <= {row["action"] for row in logs}
    assert (await client.get(BASE + "/audit-logs", headers=foreign)).json() == []

    async with env.sessions.begin() as db:
        (await db.get(User, member_id)).is_active = False
    assert (await client.get(BASE + "/auth/me", headers=member)).status_code == 401


def sse_events(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


@pytest.mark.asyncio
async def test_bootstrap_to_langgraph_chat_and_history(env, monkeypatch):
    await seed(env)
    await seed(env, config("acceptance-b"))
    client = env.client
    headers = await login(env)
    foreign = await login(env, "acceptance-b")
    mock_model = FakeListChatModel(responses=["first response", "second response"])
    monkeypatch.setattr(nodes, "build_chat_model", lambda *_args, **_kwargs: mock_model)

    created = await client.post(BASE + "/conversations", headers=headers)
    assert created.status_code == 200
    conversation_id = created.json()["id"]
    path = f"{BASE}/conversations/{conversation_id}"
    payload = {"content": "first question", "enable_memory": False}
    result = await client.post(path + "/messages", headers=headers, json=payload)
    assert result.status_code == 200, result.text
    assert result.json() == {"answer": "first response", "status": "completed"}

    stream = await client.post(path + "/stream", headers=headers,
                               json={"content": "second question", "enable_memory": False})
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    events = sse_events(stream.text)
    assert [kind for kind, _ in events][-2:] == ["completed", "done"]
    assert "".join(data["content"] for kind, data in events if kind == "token") == "second response"

    history = await client.get(path + "/messages", headers=headers)
    assert [(m["role"], m["content"]) for m in history.json()] == [
        ("user", "first question"), ("assistant", "first response"),
        ("user", "second question"), ("assistant", "second response"),
    ]
    assert (await client.get(path + "/messages", headers=foreign)).status_code == 404
    assert (await client.post(path + "/messages", headers=foreign, json=payload)).status_code == 404
    assert (await client.get(BASE + "/conversations", headers=foreign)).json() == []
    async with env.sessions() as db:
        assert await count(db, Conversation) == 1
        assert await count(db, Message) == 4


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.asyncio
async def test_graph_error_keeps_user_message_without_leaking_provider_detail(env, monkeypatch, streaming):
    await seed(env)
    headers = await login(env)
    client = env.client
    cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]

    def broken_model(*_args, **_kwargs):
        raise RuntimeError("private-provider-detail: not-for-client")

    monkeypatch.setattr(nodes, "build_chat_model", broken_model)
    path = f"{BASE}/conversations/{cid}"
    response = await client.post(path + ("/stream" if streaming else "/messages"),
                                 headers=headers, json={"content": "test error", "enable_memory": False})
    assert "private-provider-detail" not in response.text
    if streaming:
        assert response.status_code == 200
        assert [kind for kind, _ in sse_events(response.text)] == ["error", "done"]
    else:
        assert response.status_code == 502
    history = (await client.get(path + "/messages", headers=headers)).json()
    assert [(m["role"], m["content"]) for m in history] == [("user", "test error")]


@pytest.mark.asyncio
async def test_day10_history_loader_filters_scope_and_caps_rows(env, monkeypatch):
    """Even inconsistent message rows must not enter another user's context."""
    from app.agents.history_summary import MAX_HISTORY_MESSAGES
    from app.services.conversation_history import load_conversation_history
    from app.core.config import settings

    await seed(env)
    await seed(env, config("acceptance-b"))
    headers = await login(env)
    client = env.client
    cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]
    other_cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]

    async with env.sessions.begin() as db:
        conv = await db.get(Conversation, cid)
        foreign = await db.scalar(select(Tenant).where(Tenant.tenant_code == "acceptance-b"))
        member = await create_user(db, tenant_id=conv.tenant_id, username="member", password=PASSWORD)
        scope = {"tenant_id": conv.tenant_id, "user_id": conv.user_id, "conversation_id": cid}
        for i in range(MAX_HISTORY_MESSAGES + 5):
            db.add(Message(**scope, role="user", content=f"own message {i}"))
        await db.flush()
        db.add_all([
            Message(**(scope | {"tenant_id": foreign.id}), role="user", content="foreign tenant secret"),
            Message(**(scope | {"user_id": member.id}), role="user", content="foreign user secret"),
            Message(**(scope | {"conversation_id": other_cid}), role="user", content="other conversation secret"),
            Message(**scope, role="system", content="untrusted role secret"),
        ])
        await db.flush()
        history = await load_conversation_history(db, **scope)
        assert [item["content"] for item in history] == [
            f"own message {i}" for i in range(5, MAX_HISTORY_MESSAGES + 5)
        ]

    monkeypatch.setattr(settings, "llm_context_window_tokens", 8192)
    monkeypatch.setattr(settings, "llm_output_reserve_tokens", 1024)
    monkeypatch.setattr(settings, "llm_history_summary_tokens", 512)
    captured = []

    class CapturingModel:
        async def ainvoke(self, messages):
            from langchain_core.messages import AIMessage
            captured.append(messages)
            return AIMessage(content="answer")

    monkeypatch.setattr(nodes, "build_chat_model", lambda *_: CapturingModel())
    path = f"{BASE}/conversations/{cid}"
    result = await client.post(path + "/messages", headers=headers,
                               json={"content": "first", "enable_memory": False})
    assert result.status_code == 200, result.text
    stream = await client.post(path + "/stream", headers=headers,
                               json={"content": "second", "enable_memory": False})
    assert [kind for kind, _ in sse_events(stream.text)][-2:] == ["completed", "done"]
    assert len(captured) == 2
    for prompt in captured:
        assert prompt[1].content.startswith("较早历史对话摘录")
        assert all("secret" not in message.content for message in prompt)


@pytest.mark.asyncio
async def test_day11_message_cursor_pagination_and_scope(env):
    await seed(env)
    await seed(env, config("acceptance-b"))
    headers = await login(env)
    foreign = await login(env, "acceptance-b")
    client = env.client
    cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]
    other_cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]
    async with env.sessions.begin() as db:
        conv = await db.get(Conversation, cid)
        foreign_tenant = await db.scalar(select(Tenant).where(Tenant.tenant_code == "acceptance-b"))
        member = await create_user(db, tenant_id=conv.tenant_id, username="member", password=PASSWORD)
        scope = {"tenant_id": conv.tenant_id, "user_id": conv.user_id, "conversation_id": cid}
        for i in range(7):
            db.add(Message(**scope, role="user", content=f"own-{i}"))
        db.add_all([
            Message(**(scope | {"tenant_id": foreign_tenant.id}), role="user", content="foreign tenant"),
            Message(**(scope | {"user_id": member.id}), role="user", content="foreign user"),
            Message(**(scope | {"conversation_id": other_cid}), role="user", content="other conversation"),
        ])

    path = f"{BASE}/conversations/{cid}/messages/page"
    assert (await client.get(path, headers=foreign)).status_code == 404
    assert (await client.get(path, headers=headers, params={"limit": 101})).status_code == 422
    assert (await client.get(path, headers=headers, params={"before_id": 0})).status_code == 422
    collected = []
    cursor = None
    while True:
        params = {"limit": 3}
        if cursor is not None:
            params["before_id"] = cursor
        response = await client.get(path, headers=headers, params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        assert len(page["items"]) <= 3
        ids = [item["id"] for item in page["items"]]
        assert ids == sorted(ids)
        if cursor is not None:
            assert all(item_id < cursor for item_id in ids)
        collected = page["items"] + collected
        if not page["has_more"]:
            assert page["next_before_id"] is None
            break
        assert page["next_before_id"] == ids[0]
        cursor = page["next_before_id"]
    assert [item["content"] for item in collected] == [f"own-{i}" for i in range(7)]
    assert len({item["id"] for item in collected}) == 7


@pytest.mark.asyncio
async def test_day11_reply_metadata_and_memory_failure_do_not_invalidate_reply(env, monkeypatch):
    from unittest.mock import AsyncMock

    await seed(env)
    headers = await login(env)
    client = env.client
    cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]
    mock_model = FakeListChatModel(responses=["normal reply", "stream reply"])
    monkeypatch.setattr(nodes, "build_chat_model", lambda *_: mock_model)
    monkeypatch.setattr(conversations.memory_service, "search", AsyncMock(return_value=[]))
    extract = AsyncMock(side_effect=RuntimeError("private-memory-exception"))
    monkeypatch.setattr(conversations.memory_service, "extract_from_conversation", extract)

    path = f"{BASE}/conversations/{cid}"
    payload = {"content": "first", "enable_memory": True}
    normal = await client.post(path + "/messages", headers=headers, json=payload)
    assert normal.status_code == 200, normal.text
    assert normal.json() == {"answer": "normal reply", "status": "completed"}
    streamed = await client.post(path + "/stream", headers=headers,
                                 json={"content": "second", "enable_memory": True})
    assert streamed.status_code == 200 and "private-memory-exception" not in streamed.text
    events = sse_events(streamed.text)
    assert events[-2][0] == "completed" and events[-1] == ("done", {"status": "completed"})
    completion = events[-2][1]
    async with env.sessions() as db:
        rows = list(await db.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.id)))
        assert [(m.role, m.content) for m in rows] == [
            ("user", "first"), ("assistant", "normal reply"),
            ("user", "second"), ("assistant", "stream reply"),
        ]
        assert rows[1].metadata_json["reply_to"] == rows[0].id
        assert rows[3].metadata_json == {"reply_to": rows[2].id, "run_id": completion["run_id"]}
        assert completion["assistant_message_id"] == rows[3].id
        assert completion["user_message_id"] == rows[2].id
    assert extract.await_count == 2
    assert [call.args[-1] for call in extract.await_args_list] == ["first", "second"]


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.asyncio
async def test_day12_timeout_keeps_user_message_without_partial_answer(env, monkeypatch, streaming):
    import asyncio
    from unittest.mock import AsyncMock
    from langchain_core.messages import AIMessageChunk
    from app.core.config import settings

    await seed(env)
    headers = await login(env)
    cid = (await env.client.post(BASE + "/conversations", headers=headers)).json()["id"]
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.10)
    closed = asyncio.Event()

    class SlowGraph:
        async def ainvoke(self, *args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

        async def astream(self, *args, **kwargs):
            try:
                yield "messages", (AIMessageChunk(content="provisional"), {"langgraph_node": "response"})
                await asyncio.Event().wait()
            finally:
                closed.set()

    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=SlowGraph()))
    path = f"{BASE}/conversations/{cid}"
    response = await env.client.post(path + ("/stream" if streaming else "/messages"), headers=headers,
                                     json={"content": "timeout test", "enable_memory": False})
    assert closed.is_set()
    if streaming:
        assert response.status_code == 200
        events = sse_events(response.text)
        assert [kind for kind, _ in events] == ["token", "error", "done"]
        assert events[-2][1]["code"] == "execution_timeout"
        assert events[-1][1]["status"] == "failed"
    else:
        assert response.status_code == 504
    history = (await env.client.get(path + "/messages/page", headers=headers)).json()["items"]
    assert [(m["role"], m["content"]) for m in history] == [("user", "timeout test")]


@pytest.mark.asyncio
async def test_day12_optional_memory_timeout_and_db_multiturn_continuity(env, monkeypatch):
    import asyncio
    from langchain_core.messages import AIMessage
    from app.core.config import settings

    await seed(env)
    headers = await login(env)
    client = env.client
    cid = (await client.post(BASE + "/conversations", headers=headers)).json()["id"]
    monkeypatch.setattr(settings, "chat_memory_timeout_seconds", 0.05)
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 5)
    stopped = []
    prompts = []

    async def slow_memory(*args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(True)

    class CapturingModel:
        async def ainvoke(self, messages):
            prompts.append([(m.type, m.content) for m in messages])
            return AIMessage(content=f"reply-{len(prompts)}")

    monkeypatch.setattr(conversations.memory_service, "search", slow_memory)
    monkeypatch.setattr(conversations.memory_service, "extract_from_conversation", slow_memory)
    monkeypatch.setattr(nodes, "build_chat_model", lambda *_: CapturingModel())
    path = f"{BASE}/conversations/{cid}"
    normal = await client.post(path + "/messages", headers=headers,
                               json={"content": "remember blue", "enable_memory": True})
    assert normal.status_code == 200, normal.text
    stream = await client.post(path + "/stream", headers=headers,
                               json={"content": "what color?", "enable_memory": True})
    assert [kind for kind, _ in sse_events(stream.text)][-2:] == ["completed", "done"]
    assert prompts[1][-3:] == [("human", "remember blue"), ("ai", "reply-1"), ("human", "what color?")]
    assert len(stopped) == 4
    page = (await client.get(path + "/messages/page", headers=headers)).json()
    assert [(m["role"], m["content"]) for m in page["items"]] == [
        ("user", "remember blue"), ("assistant", "reply-1"), ("user", "what color?"), ("assistant", "reply-2"),
    ]


@pytest.mark.asyncio
async def test_day13_memory_lifecycle_and_scoped_history(env, monkeypatch):
    from app.core.config import settings
    from app.models.memory import Memory, MemoryVersion

    monkeypatch.setattr(settings, "embedding_api_key", "")
    await seed(env)
    await seed(env, config("acceptance-b"))
    async with env.sessions.begin() as db:
        tenant = await db.scalar(select(Tenant).where(Tenant.tenant_code == "acceptance-a"))
        member = await create_user(db, tenant_id=tenant.id, username="member", password=PASSWORD)
        member_id = member.id

    client = env.client
    admin = await login(env)
    foreign = await login(env, "acceptance-b")
    member_headers = await login(env, username="member")
    path = BASE + "/memories"

    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=member_headers)).status_code == 403
    role = await client.post(AC + "/roles", headers=admin,
                             json={"role_code": "memory-member", "role_name": "Memory member"})
    assert role.status_code == 201
    role_id = role.json()["id"]
    for permission in ("memory.read", "memory.write"):
        assert (await client.post(AC + "/role-permissions", headers=admin,
                                  json={"role_id": role_id, "permission_code": permission})).status_code == 200
    assert (await client.post(f"{AC}/users/{member_id}/roles/{role_id}", headers=admin)).status_code == 200

    async def create(headers, content, kind="preference"):
        response = await client.post(path, headers=headers, json={
            "memory_type": kind, "content": content, "importance": 0.7,
        })
        assert response.status_code == 200, response.text
        return response.json()

    item = await create(admin, "  preferred color blue  ")
    assert item["content"] == "preferred color blue"
    memory_id = item["id"]
    other = await create(admin, "literal 100%_ discount", "semantic")
    await create(admin, "literal 100XY discount", "semantic")
    await create(foreign, "preferred color foreign")
    await create(member_headers, "preferred color member")
    history = f"{path}/{memory_id}/versions"

    assert (await client.get(history, headers=admin)).json() == []
    for headers in (foreign, member_headers):
        rows = (await client.get(path, headers=headers)).json()
        assert len(rows) == 1 and rows[0]["id"] != memory_id
        assert (await client.get(history, headers=headers)).status_code == 404
        assert (await client.put(f"{path}/{memory_id}", headers=headers,
                                 json={"content": "unauthorized"})).status_code == 404
        assert (await client.delete(f"{path}/{memory_id}", headers=headers)).status_code == 404
        hits = (await client.post(path + "/search", headers=headers,
                                  json={"query": "preferred color"})).json()
        assert len(hits) == 1 and hits[0]["id"] != memory_id

    assert (await client.get(path, headers=admin, params={"memory_type": "preference"})).json()[0]["id"] == memory_id
    assert len((await client.get(path, headers=admin, params={"limit": 1})).json()) == 1
    assert (await client.get(path, headers=admin, params={"memory_type": "unknown"})).status_code == 422
    assert (await client.post(path + "/search", headers=admin,
                              json={"query": "ok", "memory_types": ["unknown"]})).status_code == 422
    hits = (await client.post(path + "/search", headers=admin,
                              json={"query": "%_", "memory_types": ["semantic"]})).json()
    assert [row["id"] for row in hits] == [other["id"]]

    for content, reason in [("preferred color green", "change 1"),
                            ("preferred color teal", "change 2"),
                            ("  preferred color teal  ", "no-op")]:
        response = await client.put(f"{path}/{memory_id}", headers=admin,
                                    json={"content": content, "reason": reason})
        assert response.status_code == 200, response.text
    versions = (await client.get(history, headers=admin)).json()
    assert versions == [
        {"version": 2, "old_content": "preferred color green",
         "new_content": "preferred color teal", "change_reason": "change 2"},
        {"version": 1, "old_content": "preferred color blue",
         "new_content": "preferred color green", "change_reason": "change 1"},
    ]
    assert (await client.get(history, headers=admin, params={"limit": 1, "offset": 1})).json() == versions[1:]
    assert (await client.get(history, headers=admin, params={"offset": -1})).status_code == 422
    assert (await client.put(f"{path}/{memory_id}", headers=admin,
                             json={"content": " ", "reason": "invalid"})).status_code == 422
    assert (await client.delete(f"{path}/{memory_id}", headers=admin)).json() == {"deleted": True}
    assert (await client.delete(f"{path}/{memory_id}", headers=admin)).json() == {"deleted": True}
    assert (await client.get(history, headers=admin)).status_code == 404
    assert (await client.put(f"{path}/{memory_id}", headers=admin,
                             json={"content": "resurrect"})).status_code == 404
    assert (await client.post(path + "/search", headers=admin,
                              json={"query": "preferred color"})).json() == []
    assert (await client.get(path, headers=admin, params={"memory_type": "preference"})).json() == []
    async with env.sessions() as db:
        stored = await db.get(Memory, memory_id)
        assert stored.status == "deleted" and stored.embedding is None
        assert stored.content == "preferred color teal"
        assert await db.scalar(select(func.count()).select_from(MemoryVersion).where(
            MemoryVersion.memory_id == memory_id)) == 2


@pytest.mark.asyncio
async def test_day13_model_extraction_skips_invalid_candidates(env, monkeypatch):
    import langchain_openai
    from app.core.config import settings
    from app.memory.service import memory_service

    monkeypatch.setattr(settings, "embedding_api_key", "")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    records = [
        {"memory_type": "invalid", "content": "invalid kind text"},
        {"memory_type": "profile", "content": "   "},
        {"memory_type": "preference", "content": "  prefers blue notebooks  ",
         "importance": 0.9, "confidence": 0.95},
        {"memory_type": "task", "content": "incorrect score", "importance": 2},
        {"memory_type": "task", "content": "finish the project", "importance": 0.6},
    ]

    class FakeExtractor:
        def __init__(self, **kwargs):
            pass

        async def ainvoke(self, messages):
            return SimpleNamespace(content=json.dumps(records))

    monkeypatch.setattr(langchain_openai, "ChatOpenAI", FakeExtractor)
    await seed(env)
    async with env.sessions() as db:
        user = await db.scalar(select(User))
        saved = await memory_service.extract_from_conversation(
            db, user.tenant_id, user.id, 123, "test")
        assert [row.content for row in saved] == ["prefers blue notebooks", "finish the project"]
        assert saved[0].confidence == 0.95
        assert saved[0].source_type == "conversation" and saved[0].source_id == "123"
        assert saved[0].importance == 0.9
        assert await memory_service.extract_from_conversation(
            db, user.tenant_id, user.id, 123, "test") == []


@pytest.mark.asyncio
async def test_day14_vector_storage_and_embedding_failure_keep_memory_lifecycle(env, monkeypatch):
    from app.memory.embedding import EmbeddingAdapter
    from app.memory.constants import MEMORY_VECTOR_DIMENSIONS
    from app.memory.service import memory_service
    from app.core.config import Settings
    from app.models.memory import Memory

    vector = [3.0, 4.0] + [0.0] * (MEMORY_VECTOR_DIMENSIONS - 2)
    replies = iter([vector, [1.0], vector])

    class FakeProvider:
        async def aembed_query(self, text):
            return next(replies)

    cfg = Settings(_env_file=None, embedding_api_key="test-key", embedding_dimensions=1536)
    monkeypatch.setattr(memory_service, "embedding", EmbeddingAdapter(cfg, provider_factory=lambda **_: FakeProvider()))
    await seed(env)
    headers = await login(env)
    path = BASE + "/memories"
    created = await env.client.post(path, headers=headers, json={"content": "喜欢蓝色笔记本"})
    assert created.status_code == 200, created.text
    memory_id = created.json()["id"]
    async with env.sessions() as db:
        item = await db.get(Memory, memory_id)
        assert list(item.embedding[:2]) == pytest.approx([0.6, 0.8])

    # An invalid replacement vector must clear the outdated embedding, while
    # content and history are committed normally.
    edited = await env.client.put(f"{path}/{memory_id}", headers=headers,
                                  json={"content": "喜欢绿色笔记本", "reason": "update"})
    assert edited.status_code == 200, edited.text
    async with env.sessions() as db:
        assert (await db.get(Memory, memory_id)).embedding is None
    versions = (await env.client.get(f"{path}/{memory_id}/versions", headers=headers)).json()
    assert versions[0]["new_content"] == "喜欢绿色笔记本"
    assert (await env.client.put(f"{path}/{memory_id}", headers=headers,
                                 json={"content": "喜欢紫色笔记本"})).status_code == 200
    async with env.sessions() as db:
        assert list((await db.get(Memory, memory_id)).embedding[:2]) == pytest.approx([0.6, 0.8])


@pytest.mark.asyncio
async def test_day14_vector_sql_failure_rolls_back_only_savepoint(env, caplog):
    from app.memory.service import MemoryService
    from app.memory.embedding import EmbeddingAdapter
    from app.core.config import Settings
    from app.models.memory import Memory
    from app.memory.constants import MEMORY_VECTOR_DIMENSIONS

    class FakeProvider:
        async def aembed_query(self, text):
            return [1.0] + [0.0] * (MEMORY_VECTOR_DIMENSIONS - 1)

    service = MemoryService(EmbeddingAdapter(
        Settings(_env_file=None, embedding_api_key="test-key", embedding_dimensions=1536),
        provider_factory=lambda **_: FakeProvider()))
    await seed(env)
    await seed(env, config("acceptance-b"))
    async with env.sessions() as db:
        first, second = (await db.scalars(select(User).order_by(User.id))).all()
        own = await service.create(db, first.tenant_id, first.id, "profile", "keyword own")
        await service.create(db, second.tenant_id, second.id, "profile", "keyword foreign")
        deleted = await service.create(db, first.tenant_id, first.id, "profile", "keyword deleted")
        await service.forget(db, first.tenant_id, first.id, deleted.id)
        await service.create(db, first.tenant_id, first.id, "task", "keyword task")

        # SQLite cannot execute the pgvector <=> operator: this exercises an
        # actual SQLAlchemy database error inside a SAVEPOINT.
        hits = await service.search(db, first.tenant_id, first.id, "keyword", ["profile"])
        assert [item.id for item in hits] == [own.id]
        assert "vector retrieval failed" in caplog.text
        assert db.is_active and not db.in_nested_transaction()
        assert await db.scalar(select(func.count()).select_from(Memory)) == 4
        edited = await service.update(db, first.tenant_id, first.id, own.id, "keyword updated")
        assert edited.content == "keyword updated"
        history = await service.versions(db, first.tenant_id, first.id, own.id)
        assert history[0].old_content == "keyword own"


@pytest.mark.asyncio
async def test_day15_automatic_exact_merge_is_scoped_and_skips_embedding_for_duplicates(env):
    from unittest.mock import AsyncMock
    from app.memory.schemas import ExtractedMemory
    from app.memory.service import MemoryService
    from app.models.memory import Memory, MemoryVersion

    extractor = SimpleNamespace(extract=AsyncMock())
    embedding = SimpleNamespace(embed=AsyncMock(return_value=None))
    service = MemoryService(embedding=embedding, extractor=extractor)
    await seed(env)
    await seed(env, config("acceptance-b"))
    async with env.sessions() as db:
        first, second = (await db.scalars(select(User).order_by(User.id))).all()
        member = await create_user(db, tenant_id=first.tenant_id, username="member", password=PASSWORD)
        await db.commit()
        extractor.extract.return_value = [ExtractedMemory(
            memory_type="preference", content="I prefer green tea", importance=0.6)]
        inserted = await service.extract_from_conversation(db, first.tenant_id, first.id, 101, "first")
        assert len(inserted) == 1
        original_id = inserted[0].id
        assert inserted[0].metadata_json == {"observed_conversation_ids": ["101"]}
        extractor.extract.return_value = [ExtractedMemory(
            memory_type="preference", content="  I   PREFER green tea ", importance=0.9, confidence=0.95)]
        assert await service.extract_from_conversation(db, first.tenant_id, first.id, 102, "second") == []
        assert await service.extract_from_conversation(db, first.tenant_id, first.id, 102, "retry") == []
        assert embedding.embed.await_count == 1
        item = await db.get(Memory, original_id)
        assert item.content == "I prefer green tea" and item.source_id == "101"
        assert item.importance == 0.9 and item.confidence == 0.95
        assert item.metadata_json == {"observed_conversation_ids": ["101", "102"]}
        assert await db.scalar(select(func.count()).select_from(MemoryVersion)) == 0

        # The same text in another owner or type must be independent.
        assert len(await service.extract_from_conversation(db, second.tenant_id, second.id, 103, "other tenant")) == 1
        assert len(await service.extract_from_conversation(db, first.tenant_id, member.id, 103, "other user")) == 1
        extractor.extract.return_value = [ExtractedMemory(
            memory_type="semantic", content="I prefer green tea")]
        assert len(await service.extract_from_conversation(db, first.tenant_id, first.id, 104, "new type")) == 1
        extractor.extract.return_value = [ExtractedMemory(
            memory_type="preference", content="I do not prefer green tea")]
        assert len(await service.extract_from_conversation(db, first.tenant_id, first.id, 105, "negation")) == 1
        # User-authored manual records can suppress the same automatic fact,
        # but their scores/content/metadata are not rewritten.
        manual = await service.create(db, first.tenant_id, first.id, "task", "Finish course", 0.2)
        extractor.extract.return_value = [ExtractedMemory(
            memory_type="task", content="finish course", importance=1, confidence=1)]
        assert await service.extract_from_conversation(db, first.tenant_id, first.id, 106, "manual fact") == []
        await db.refresh(manual)
        assert manual.importance == 0.2 and manual.metadata_json == {}
        assert manual.content == "Finish course" and manual.source_type == "manual"
        assert await db.scalar(select(func.count()).select_from(Memory)) == 6


@pytest.mark.asyncio
async def test_day15_duplicate_preview_api_is_read_only_and_scoped(env, monkeypatch):
    from app.core.config import settings
    from app.models.memory import Memory
    monkeypatch.setattr(settings, "embedding_api_key", "")
    await seed(env)
    await seed(env, config("acceptance-b"))
    async with env.sessions.begin() as db:
        tenant = await db.scalar(select(Tenant).where(Tenant.tenant_code == "acceptance-a"))
        await create_user(db, tenant_id=tenant.id, username="member", password=PASSWORD)
    admin = await login(env)
    foreign = await login(env, "acceptance-b")
    member = await login(env, username="member")
    path = BASE + "/memories"
    body = {"memory_type": "preference", "content": "  I PREFER green tea "}
    first = (await env.client.post(path, headers=admin, json=body)).json()["id"]
    second = (await env.client.post(path, headers=foreign, json=body)).json()["id"]
    deleted = (await env.client.post(path, headers=admin, json=body)).json()["id"]
    await env.client.delete(f"{path}/{deleted}", headers=admin)
    body["content"] = "i   prefer green tea"
    assert (await env.client.post(path + "/duplicates", json=body)).status_code == 401
    assert (await env.client.post(path + "/duplicates", headers=member, json=body)).status_code == 403
    for headers, row_id in ((admin, first), (foreign, second)):
        result = await env.client.post(path + "/duplicates", headers=headers, json=body)
        assert result.status_code == 200, result.text
        assert [(x["id"], x["match_type"], x["similarity"]) for x in result.json()] == [(row_id, "exact", 1.0)]
    assert (await env.client.post(path + "/duplicates", headers=admin,
        json={**body, "memory_type": "task"})).json() == []
    assert (await env.client.post(path + "/duplicates", headers=admin,
        json={**body, "top_k": 31})).status_code == 422
    async with env.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Memory)) == 3


@pytest.mark.asyncio
async def test_day15_preview_similarity_advisory_and_sql_failure_degrades(env, monkeypatch):
    from unittest.mock import AsyncMock
    from app.memory.repository import MemoryRepository
    from app.memory.service import MemoryService
    vector = [1.0] + [0.0] * 1535
    service = MemoryService(embedding=SimpleNamespace(embed=AsyncMock(return_value=vector)))
    await seed(env)
    async with env.sessions() as db:
        user = await db.scalar(select(User))
        exact = await service.create(db, user.tenant_id, user.id, "preference", "tea preferences")
        near = await service.create(db, user.tenant_id, user.id, "preference", "enjoys green tea")
        low = await service.create(db, user.tenant_id, user.id, "preference", "likes football")
        # SQLite fails on <=>; exact result survives and session remains usable.
        result = await service.duplicate_preview(db, user.tenant_id, user.id, "preference", "tea preferences")
        assert [x["id"] for x in result] == [exact.id]
        assert db.is_active and not db.in_nested_transaction()
        # Exercise the pgvector result consumer with controlled distances.
        mock = AsyncMock(return_value=[(exact, 0), (near, 0.05), (low, 0.5)])
        monkeypatch.setattr(MemoryRepository, "vector_matches", mock)
        result = await service.duplicate_preview(db, user.tenant_id, user.id, "preference", "tea preferences")
        assert [(x["id"], x["match_type"]) for x in result] == [(exact.id, "exact"), (near.id, "similar")]
        assert result[1]["similarity"] == pytest.approx(0.95)
        assert (await db.get(type(near), near.id)).status == "active"
        assert "memories.tenant_id" in str(mock.call_args.args[1])


@pytest.mark.asyncio
async def test_day15_exact_match_scans_past_first_page(env):
    from app.memory.repository import MemoryRepository
    from app.models.memory import Memory
    await seed(env)
    async with env.sessions() as db:
        user = await db.scalar(select(User))
        db.add_all([Memory(tenant_id=user.tenant_id, user_id=user.id, memory_type="task",
                           content=f"unrelated task {i}", embedding=None)
                    for i in range(105)])
        target = Memory(tenant_id=user.tenant_id, user_id=user.id, memory_type="task",
                        content=" Finish   this project", embedding=None)
        db.add(target)
        await db.commit()
        matches = await MemoryRepository.exact_ids(
            db, user.tenant_id, user.id, "task", "finish this project", limit=5)
        assert matches == [target.id]


@pytest.mark.asyncio
async def test_day15_failed_later_observation_preserves_committed_snapshot(env, monkeypatch, caplog):
    from unittest.mock import AsyncMock
    from app.memory.schemas import ExtractedMemory
    from app.memory.service import MemoryService
    from app.models.memory import Memory

    candidates = [
        ExtractedMemory(memory_type="task", content="finish first task"),
        ExtractedMemory(memory_type="task", content="finish second task"),
        ExtractedMemory(memory_type="task", content="finish third task"),
    ]
    service = MemoryService(embedding=SimpleNamespace(embed=AsyncMock(return_value=None)),
                           extractor=SimpleNamespace(extract=AsyncMock(return_value=candidates)))
    persist = service._persist_extracted

    async def fail_second(db, tenant_id, user_id, conversation_id, candidate):
        if candidate is candidates[1]:
            await db.scalar(select(User.id))
            raise RuntimeError("PRIVATE-WRITE-ERROR")
        return await persist(db, tenant_id, user_id, conversation_id, candidate)

    monkeypatch.setattr(service, "_persist_extracted", fail_second)
    await seed(env)
    async with env.sessions() as db:
        user = await db.scalar(select(User))
        result = await service.extract_from_conversation(db, user.tenant_id, user.id, 1, "tasks")
        assert [item.content for item in result] == ["finish first task"]
        assert await db.scalar(select(func.count()).select_from(Memory)) == 1
        assert db.is_active and db.in_transaction()  # SELECT above started a fresh transaction.
        assert "PRIVATE-WRITE-ERROR" not in caplog.text


@pytest.mark.asyncio
async def test_day16_memory_management_flow(env, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "embedding_api_key", "")
    await seed(env)
    headers = await login(env)
    path = BASE + "/memories"

    async def request(method, suffix="", status=200, **kwargs):
        result = await env.client.request(method, path + suffix, headers=headers, **kwargs)
        assert result.status_code == status, result.text
        return result.json()

    body = {"content": "每周整理笔记", "memory_type": "task"}
    row = await request("POST", json=body)
    key = "/" + str(row["id"])
    assert await request("GET", key + "/versions") == []
    matches = await request("POST", "/duplicates", json={**body, "top_k": 6})
    assert matches[0]["id"] == row["id"] and matches[0]["match_type"] == "exact"
    for i in range(1, 13):
        await request("PUT", key, json={"content": f"每周整理笔记第{i}版", "reason": f"修改{i}"})
    versions = await request("GET", key + "/versions?limit=11&offset=0")
    assert versions[0]["change_reason"] == "修改12"
    assert versions[0]["old_content"] == "每周整理笔记第11版"
    assert len(versions) == 11
    tail = await request("GET", key + "/versions?limit=11&offset=10")
    assert [v["version"] for v in versions[:10]+tail] == list(range(12, 0, -1))
    search = {"query": "整理", "memory_types": ["task"], "top_k": 30}
    assert (await request("POST", "/search", json=search))[0]["id"] == row["id"]
    assert await request("GET", "?memory_type=relationship") == []
    await request("DELETE", key)
    assert await request("GET", "?memory_type=task") == []
    assert await request("POST", "/search", json=search) == []
    await request("GET", key + "/versions", status=404)
