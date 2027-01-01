from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_permissions, UserContext
from app.core.database import get_db
from app.models.identity import Tenant
from app.models.integration import Skill
from app.skills.builtin import register_builtin_skills
from app.skills.contracts import effective_schema
from app.skills.registry import skill_registry
from app.skills.executor import ApprovalRequired, SkillExecutor

router = APIRouter(prefix="/skills", tags=["skills"])
register_builtin_skills()
executor = SkillExecutor(skill_registry)


class SkillRegister(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    skill_code: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{1,63}$")
    skill_name: str = Field(min_length=2, max_length=128)
    description: str = Field(default="", max_length=1000)
    handler_key: str = Field(max_length=64)
    input_schema: dict = Field(default_factory=dict)
    version: str = Field(default="1.0.0", min_length=1, max_length=32)


class SkillExecute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: dict = Field(default_factory=dict)


def describe(handler, row=None):
    return {
        "name": row.skill_code if row else handler.name,
        "display_name": row.skill_name if row else handler.name,
        "description": (row.description if row else None) or handler.description,
        "builtin": row is None,
        "version": row.version if row else "1.0.0",
        "risk_level": handler.risk_level,
        "input_schema": effective_schema(handler.input_schema, row.input_schema) if row else handler.input_schema,
        **({"id": row.id} if row else {}),
    }


def resolve_alias(row):
    config = row.implementation_config
    if not isinstance(config, dict) or not isinstance(config.get("handler_key"), str):
        raise ValueError("Missing handler")
    handler = skill_registry.get(config["handler_key"])
    return handler, describe(handler, row)


async def resolve(db, tenant_id, name):
    row = await db.scalar(select(Skill).where(
        Skill.tenant_id == tenant_id, Skill.skill_code == name
    ).order_by(Skill.id).limit(1))
    try:
        if row is None:
            handler = skill_registry.get(name)
            return handler, describe(handler)
        if row.enabled:
            return resolve_alias(row)
    except (KeyError, ValueError):
        pass
    raise HTTPException(404, "Skill not found")


@router.get("")
async def list_skills(db: AsyncSession = Depends(get_db),
                      ctx: UserContext = Depends(require_permissions("skill.read"))):
    rows = await db.scalars(select(Skill).where(
        Skill.tenant_id == ctx.tenant_id).order_by(Skill.id))
    seen = set()
    result = []
    for row in rows:
        if row.skill_code in seen:
            continue
        seen.add(row.skill_code)
        if row.enabled:
            try:
                result.append(resolve_alias(row)[1])
            except (KeyError, ValueError):
                continue
    return result + [describe(h) for h in skill_registry.list() if h.name not in seen]


@router.get("/{name}")
async def skill_detail(name: str, db: AsyncSession = Depends(get_db),
                       ctx: UserContext = Depends(require_permissions("skill.read"))):
    return (await resolve(db, ctx.tenant_id, name))[1]


@router.post("/register")
async def register_skill(payload: SkillRegister, db: AsyncSession = Depends(get_db),
                         ctx: UserContext = Depends(require_permissions("skill.register"))):
    try:
        handler = skill_registry.get(payload.handler_key)
        schema = effective_schema(handler.input_schema, payload.input_schema)
    except (KeyError, ValueError):
        raise HTTPException(422, "Invalid handler or input schema") from None
    # Serialize registrations per tenant on PostgreSQL, including disabled codes.
    await db.scalar(select(Tenant.id).where(Tenant.id == ctx.tenant_id).with_for_update(key_share=True))
    existing = await db.scalar(select(Skill.id).where(
        Skill.tenant_id == ctx.tenant_id, Skill.skill_code == payload.skill_code))
    if existing is not None or any(h.name == payload.skill_code for h in skill_registry.list()):
        raise HTTPException(409, "Skill code already exists")
    item = Skill(tenant_id=ctx.tenant_id, skill_code=payload.skill_code,
                 skill_name=payload.skill_name, description=payload.description,
                 version=payload.version, input_schema=schema,
                 implementation_config={"handler_key": payload.handler_key})
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return {"id": item.id, "skill_code": item.skill_code}


@router.post("/{name}/execute")
async def execute_skill(name: str, payload: SkillExecute, db: AsyncSession = Depends(get_db),
                        ctx: UserContext = Depends(require_permissions("skill.execute"))):
    handler, info = await resolve(db, ctx.tenant_id, name)
    try:
        result = await executor.execute(handler.name, payload.arguments, ctx,
                                        constraints=None if info["builtin"] else info["input_schema"])
        return {"tool": name, "result": result}
    except ApprovalRequired:
        raise HTTPException(409, "Approval required") from None
    except PermissionError:
        raise HTTPException(403, "Skill execution denied") from None
    except ValueError:
        raise HTTPException(422, "Invalid skill arguments") from None
    except TimeoutError:
        raise HTTPException(504, "Skill timed out") from None
    except Exception:
        raise HTTPException(500, "Skill execution failed") from None
