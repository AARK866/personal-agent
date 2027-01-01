
from copy import deepcopy
from dataclasses import dataclass, replace
import inspect
import re

from jsonschema import Draft202012Validator
from typing import Callable, Awaitable, Any

@dataclass(frozen=True)
class SkillDefinition:
    name: str
    description: str
    input_schema: dict
    handler: Callable[..., Awaitable[Any]]
    risk_level: str = "low"

class SkillRegistry:
    def __init__(self):
        self._skills: dict[str, SkillDefinition] = {}

    def register(self, skill: SkillDefinition):
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", skill.name):
            raise ValueError("Invalid skill name")
        if not inspect.iscoroutinefunction(skill.handler) or not skill.description.strip():
            raise ValueError("Expected an async handler and description")
        schema = skill.input_schema
        Draft202012Validator.check_schema(schema)
        if (not isinstance(schema, dict) or schema.get("type") != "object"
                or schema.get("additionalProperties") is not False):
            raise ValueError("Expected closed object schema")
        signature = inspect.signature(skill.handler)
        try:
            signature.bind(**dict.fromkeys(schema.get("required", [])))
            signature.bind(**dict.fromkeys(schema.get("properties", {})))
        except TypeError as exc:
            raise ValueError("Schema does not match handler") from exc
        if skill.name in self._skills:
            raise ValueError(f"Skill already registered: {skill.name}")
        self._skills[skill.name] = replace(skill, input_schema=deepcopy(schema))

    def get(self, name: str) -> SkillDefinition:
        if name not in self._skills:
            raise KeyError(name)
        item = self._skills[name]
        return replace(item, input_schema=deepcopy(item.input_schema))

    def list(self):
        return [self.get(key) for key in sorted(self._skills)]

skill_registry = SkillRegistry()
