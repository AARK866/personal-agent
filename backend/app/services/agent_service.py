
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.agent import Agent, Conversation, Message
from app.agents.graph import get_agent_graph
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
    user_msg = Message(tenant_id=ctx.tenant_id, conversation_id=conversation.id,
                       user_id=ctx.user_id, role="user", content=content)
    db.add(user_msg)
    await db.commit()
    graph = await get_agent_graph()
    config = {"configurable": {"thread_id": f"conversation-{conversation.id}"}}
    result = await graph.ainvoke({
        "tenant_id": ctx.tenant_id, "user_id": ctx.user_id,
        "conversation_id": conversation.id, "user_input": content,
        "short_memory": [], "long_memory": [], "agent_results": [],
        "tool_calls": [], "execution_status": "running",
        "retry_count": 0
    }, config=config)
    answer = result.get("final_result") or "任务已处理。"
    db.add(Message(tenant_id=ctx.tenant_id, conversation_id=conversation.id,
                   user_id=ctx.user_id, role="assistant", content=answer))
    await db.commit()
    return answer
