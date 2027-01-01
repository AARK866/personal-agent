import asyncio

from jsonschema import Draft202012Validator

from app.mcp.policy import authorize_tool
from app.security.rbac import has_permissions
from app.skills.contracts import effective_schema
from app.skills.registry import SkillRegistry


class ApprovalRequired(Exception):
    pass


class SkillExecutor:
    def __init__(self, registry: SkillRegistry, timeout=10):
        self.registry = registry
        self.timeout = timeout

    async def execute(self, name: str, arguments: dict, context, *, constraints=None):
        if (not getattr(context, "user_id", None) or not getattr(context, "tenant_id", None)
                or not has_permissions(getattr(context, "permissions", ()), "skill.execute")):
            raise PermissionError("Missing execution permission")
        skill = self.registry.get(name)
        if authorize_tool(skill.risk_level, context.roles).requires_approval:
            raise ApprovalRequired()
        schema = effective_schema(skill.input_schema, constraints) if constraints else skill.input_schema
        if not Draft202012Validator(schema).is_valid(arguments):
            raise ValueError("Invalid skill arguments")
        async with asyncio.timeout(self.timeout):
            return await skill.handler(**arguments)
