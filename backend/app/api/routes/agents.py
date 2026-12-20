from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.dependencies import require_permissions, UserContext
from app.models.agent import Agent
from app.models.advanced import AgentDependency, AgentRun
from app.schemas.agent import AgentCreate
from app.agents.team import execute_team

router = APIRouter(prefix="/agents", tags=["agents"])

class TeamMemberCreate(BaseModel):
    child_agent_id: int
    role: str = "specialist"
class TeamRunRequest(BaseModel):
    input_text: str = Field(min_length=1, max_length=20000)

@router.get("")
async def list_agents(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("agent.read"))):
    rows = await db.scalars(select(Agent).where(
        Agent.tenant_id == ctx.tenant_id, Agent.owner_user_id == ctx.user_id).order_by(Agent.id.desc()))
    return [{"id": x.id, "agent_code": x.agent_code, "agent_name": x.agent_name,
             "agent_type": x.agent_type, "description": x.description, "status": x.status} for x in rows]

@router.post("")
async def create_agent(payload: AgentCreate, db: AsyncSession = Depends(get_db),
                       ctx: UserContext = Depends(require_permissions("agent.create"))):
    item = Agent(tenant_id=ctx.tenant_id, owner_user_id=ctx.user_id, **payload.model_dump())
    db.add(item); await db.commit(); await db.refresh(item)
    return {"id": item.id, "agent_name": item.agent_name}

@router.post("/{agent_id}/team")
async def add_team_member(agent_id: int, payload: TeamMemberCreate,
                          db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("agent.manage"))):
    parent = await db.scalar(select(Agent).where(
        Agent.id == agent_id, Agent.tenant_id == ctx.tenant_id, Agent.owner_user_id == ctx.user_id))
    child = await db.scalar(select(Agent).where(
        Agent.id == payload.child_agent_id, Agent.tenant_id == ctx.tenant_id, Agent.owner_user_id == ctx.user_id))
    if not parent or not child: raise HTTPException(404, "Agent not found")
    if parent.id == child.id: raise HTTPException(422, "Agent cannot depend on itself")
    exists = await db.scalar(select(AgentDependency).where(
        AgentDependency.parent_agent_id == parent.id, AgentDependency.child_agent_id == child.id))
    if not exists:
        db.add(AgentDependency(tenant_id=ctx.tenant_id, parent_agent_id=parent.id,
                               child_agent_id=child.id, role=payload.role))
        await db.commit()
    return {"parent_agent_id": parent.id, "child_agent_id": child.id}

@router.post("/{agent_id}/run")
async def run_team(agent_id: int, payload: TeamRunRequest, db: AsyncSession = Depends(get_db),
                   ctx: UserContext = Depends(require_permissions("agent.execute"))):
    try:
        return await execute_team(db, ctx.tenant_id, ctx.user_id, agent_id, payload.input_text)
    except ValueError as exc: raise HTTPException(404, str(exc))
    except Exception as exc: raise HTTPException(502, f"Multi-Agent execution failed: {str(exc)[:250]}")

@router.get("/runs")
async def list_runs(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("agent.read"))):
    rows = await db.scalars(select(AgentRun).where(
        AgentRun.tenant_id == ctx.tenant_id, AgentRun.user_id == ctx.user_id).order_by(AgentRun.id.desc()).limit(50))
    return [{"id": x.id, "parent_agent_id": x.parent_agent_id, "status": x.status,
             "input_text": x.input_text, "result": x.result, "created_at": x.created_at} for x in rows]
