import asyncio
from sqlalchemy import select
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from app.core.config import settings
from app.models.agent import Agent
from app.models.advanced import AgentDependency, AgentRun

async def execute_team(db, tenant_id: int, user_id: int, parent_agent_id: int, input_text: str):
    parent = await db.scalar(select(Agent).where(
        Agent.id == parent_agent_id, Agent.tenant_id == tenant_id, Agent.owner_user_id == user_id, Agent.status == "active"))
    if not parent:
        raise ValueError("Agent not found")
    deps = await db.scalars(select(AgentDependency).where(
        AgentDependency.tenant_id == tenant_id, AgentDependency.parent_agent_id == parent_agent_id))
    child_ids = [x.child_agent_id for x in deps]
    children = list((await db.scalars(select(Agent).where(
        Agent.id.in_(child_ids), Agent.tenant_id == tenant_id,
        Agent.owner_user_id == user_id, Agent.status == "active"))).all()) if child_ids else []
    run = AgentRun(tenant_id=tenant_id, user_id=user_id, parent_agent_id=parent_agent_id,
                   input_text=input_text, status="running")
    db.add(run); await db.flush()
    try:
        if not settings.llm_api_key:
            raise RuntimeError("LLM_API_KEY 未配置")
        model = ChatOpenAI(model=settings.llm_model, api_key=settings.llm_api_key,
                           base_url=settings.llm_base_url, temperature=settings.llm_temperature)
        async def invoke_specialist(child):
            result = await model.ainvoke([
                SystemMessage(content=child.system_prompt or f"你是{child.agent_name}，负责{child.description or child.agent_type}。"),
                HumanMessage(content=input_text)
            ])
            return {"agent_id": child.id, "agent_name": child.agent_name,
                    "role": child.agent_type, "content": str(result.content)}
        outputs = await asyncio.gather(*(invoke_specialist(child) for child in children))
        if outputs:
            synthesis = await model.ainvoke([
                SystemMessage(content=parent.system_prompt or "你是主 Agent，请综合各专家的结果，给出完整、去重、有结论的答复。"),
                HumanMessage(content="用户需求：\n" + input_text + "\n\n专家结果：\n" +
                    "\n\n".join(f"[{x['agent_name']}]\n{x['content']}" for x in outputs))
            ])
            final = str(synthesis.content)
        else:
            result = await model.ainvoke([SystemMessage(content=parent.system_prompt or "你是个人助理。"),
                                          HumanMessage(content=input_text)])
            final = str(result.content)
        run.plan = {"agents": [{"id": x.id, "name": x.agent_name} for x in children]}
        run.result = {"specialists": outputs, "final": final}
        run.status = "completed"
        await db.commit()
        return {"run_id": run.id, "status": run.status, "specialists": outputs, "answer": final}
    except Exception as exc:
        run.status = "failed"; run.result = {}; await db.commit()
        raise
