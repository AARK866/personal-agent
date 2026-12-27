
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.agent import Agent, Conversation, Message
from app.agents.runtime import ExecutionInput, agent_runtime
from app.security.rbac import has_permissions
from fastapi import HTTPException
from app.core.dependencies import UserContext

async def create_default_agent(db: AsyncSession, ctx: UserContext):
    agent = Agent(
        tenant_id=ctx.tenant_id, owner_user_id=ctx.user_id,
        agent_code="personal-main", agent_name="Personal Assistant",
        agent_type="personal",
        system_prompt="You are a careful personal work assistant. Respect user permissions."
    )
    db.add(agent)
    await db.commit()
    await db.refresh(agent)
    return agent

async def create_conversation(db: AsyncSession, ctx: UserContext, agent_id: int, title: str):
    agent = await db.scalar(select(Agent).where(
        Agent.id == agent_id, Agent.tenant_id == ctx.tenant_id,
        Agent.owner_user_id == ctx.user_id
    ))
    if not agent:
        return None
    conv = Conversation(tenant_id=ctx.tenant_id, user_id=ctx.user_id, agent_id=agent_id, title=title)
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv

async def run_turn(db: AsyncSession, ctx: UserContext, conversation: Conversation, content: str):
    # Legacy internal entry point: do not bypass the same permission and scope
    # controls as the public conversation route. The caller supplies a live ctx.
    if not has_permissions(ctx.permissions, "conversation.write", "agent.execute"):
        raise HTTPException(403, "Missing required permission")
    conv = await db.scalar(select(Conversation).where(
        Conversation.id == conversation.id, Conversation.tenant_id == ctx.tenant_id,
        Conversation.user_id == ctx.user_id, Conversation.status == "active"))
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    agent = await db.scalar(select(Agent).where(
        Agent.id == conv.agent_id, Agent.tenant_id == ctx.tenant_id,
        Agent.owner_user_id == ctx.user_id, Agent.status == "active"))
    if agent is None:
        raise HTTPException(404, "Agent not found")
    history_rows = await db.scalars(select(Message).where(
        Message.conversation_id == conv.id, Message.tenant_id == ctx.tenant_id,
        Message.user_id == ctx.user_id).order_by(Message.id.desc()).limit(20))
    request = ExecutionInput(
        tenant_id=ctx.tenant_id, user_id=ctx.user_id, agent_id=agent.id,
        conversation_id=conv.id, user_input=content, system_prompt=agent.system_prompt,
        model_overrides=agent.model_config_json or {},
        history=[{"role": item.role, "content": item.content}
                 for item in reversed(list(history_rows)) if item.role in {"user", "assistant"}],
    )
    db.add(Message(tenant_id=ctx.tenant_id, conversation_id=conv.id,
                   user_id=ctx.user_id, role="user", content=content))
    await db.commit()
    result = await agent_runtime.invoke(request)
    db.add(Message(tenant_id=ctx.tenant_id, conversation_id=conv.id,
                   user_id=ctx.user_id, role="assistant", content=result.answer))
    await db.commit()
    return result.answer
