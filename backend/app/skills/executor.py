from jsonschema import validate, ValidationError
from app.skills.registry import SkillRegistry

class SkillExecutor:
    def __init__(self, registry: SkillRegistry):
        self.registry = registry

    async def execute(self, name: str, arguments: dict, context):
        skill = self.registry.get(name)
        validate(instance=arguments, schema=skill.input_schema)
        if not context or not getattr(context, "user_id", None) or not getattr(context, "tenant_id", None):
            raise PermissionError("Missing authenticated execution context")
        return await skill.handler(**arguments)
