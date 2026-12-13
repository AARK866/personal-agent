
from dataclasses import dataclass
from typing import Callable, Awaitable, Any

@dataclass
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
        if skill.name in self._skills:
            raise ValueError(f"Skill already registered: {skill.name}")
        self._skills[skill.name] = skill

    def get(self, name: str) -> SkillDefinition:
        if name not in self._skills:
            raise KeyError(name)
        return self._skills[name]

    def list(self):
        return list(self._skills.values())

skill_registry = SkillRegistry()
