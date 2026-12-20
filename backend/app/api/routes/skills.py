from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.dependencies import require_permissions, UserContext
from app.core.database import get_db
from app.models.integration import Skill
from app.skills.registry import skill_registry
from app.skills.executor import SkillExecutor
from app.skills.builtin import register_builtin_skills
from app.mcp.policy import authorize_tool
from jsonschema import validate

router = APIRouter(prefix="/skills", tags=["skills"])
executor = SkillExecutor(skill_registry)

class SkillRegister(BaseModel):
    skill_code: str = Field(min_length=2, max_length=64)
    skill_name: str = Field(min_length=2, max_length=128)
    description: str = ""
    handler_key: str
    input_schema: dict = Field(default_factory=dict)
    version: str = "1.0.0"

class SkillExecute(BaseModel):
    arguments: dict = Field(default_factory=dict)

@router.get("")
async def list_skills(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("skill.read"))):
    register_builtin_skills()
    rows = await db.scalars(select(Skill).where(
        Skill.tenant_id == ctx.tenant_id, Skill.enabled.is_(True)))
    persisted = [{"id": x.id, "name": x.skill_code, "display_name": x.skill_name,
        "description": x.description, "version": x.version, "risk_level": "low",
        "input_schema": x.input_schema} for x in rows]
    return persisted + [{"name": x.name, "description": x.description,
        "risk_level": x.risk_level, "input_schema": x.input_schema, "builtin": True}
        for x in skill_registry.list()]

@router.post("/register")
async def register_skill(payload: SkillRegister, db: AsyncSession = Depends(get_db),
                         ctx: UserContext = Depends(require_permissions("skill.register"))):
    register_builtin_skills()
    try:
        handler = skill_registry.get(payload.handler_key)
    except KeyError:
        raise HTTPException(422, "handler_key must refer to an allowlisted built-in handler")
    row = await db.scalar(select(Skill).where(
        Skill.tenant_id == ctx.tenant_id, Skill.skill_code == payload.skill_code))
    if row:
        raise HTTPException(409, "Skill code already exists")
    item = Skill(tenant_id=ctx.tenant_id, skill_code=payload.skill_code,
        skill_name=payload.skill_name, description=payload.description,
        version=payload.version, input_schema=payload.input_schema or handler.input_schema,
        implementation_config={"handler_key": payload.handler_key})
    db.add(item); await db.commit(); await db.refresh(item)
    return {"id": item.id, "skill_code": item.skill_code}

@router.post("/{name}/execute")
async def execute_skill(name: str, payload: SkillExecute,
                        db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("skill.execute"))):
    register_builtin_skills()
    try:
        persisted = await db.scalar(select(Skill).where(
            Skill.tenant_id == ctx.tenant_id, Skill.skill_code == name, Skill.enabled.is_(True)))
        handler_name = persisted.implementation_config.get("handler_key") if persisted else name
        definition = skill_registry.get(handler_name)
        if persisted:
            validate(instance=payload.arguments, schema=persisted.input_schema)
        policy = authorize_tool(definition.risk_level, ctx.roles)
        if policy.requires_approval:
            raise HTTPException(409, "该工具需要审批后执行")
        result = await executor.execute(handler_name, payload.arguments, ctx)
        return {"tool": name, "result": result}
    except HTTPException:
        raise
    except KeyError:
        raise HTTPException(404, "Skill not found")
    except (ValueError, PermissionError) as exc:
        raise HTTPException(403, str(exc))
    except Exception as exc:
        raise HTTPException(422, f"Skill execution failed: {str(exc)[:200]}")
