import asyncio
from types import SimpleNamespace

import pytest

from app.skills.contracts import effective_schema
from app.skills.executor import ApprovalRequired, SkillExecutor
from app.skills.registry import SkillDefinition, SkillRegistry

BASE = {"type": "object", "properties": {"text": {"type": "string", "maxLength": 20}},
        "required": ["text"], "additionalProperties": False}


@pytest.mark.parametrize("schema", [
    {"$ref": "unknown"}, {"additionalProperties": True}, {"required": ["other"]},
    {"properties": {"text": {"pattern": ".*"}}}, {"properties": {"text": {"enum": []}}},
    {"properties": {"text": {"minLength": 21}}}, {"properties": {"text": {"maxLength": True}}},
    {"properties": {"text": {"type": "integer"}}}, {"properties": {"x": {}}},
])
def test_day17_invalid_contract(schema):
    with pytest.raises(ValueError):
        effective_schema(BASE, schema)


def test_day17_registry_snapshot():
    async def echo(text):
        return text
    registry = SkillRegistry()
    definition = SkillDefinition("echo", "echo text", BASE, echo)
    registry.register(definition)
    registry.get("echo").input_schema.clear()
    assert registry.list()[0].input_schema == BASE
    with pytest.raises(ValueError):
        registry.register(definition)
    with pytest.raises(ValueError):
        registry.register(SkillDefinition("other", "bad schema", {**BASE, "required": []}, echo))


@pytest.mark.asyncio
async def test_day17_policy_and_timeout():
    async def wait(text):
        await asyncio.sleep(1)
    registry = SkillRegistry()
    for risk in ["low", "high"]:
        registry.register(SkillDefinition(risk, "test", BASE, wait, risk))
    executor = SkillExecutor(registry, timeout=0.01)
    ctx = SimpleNamespace(user_id=1, tenant_id=1, roles=["admin"], permissions=[])
    with pytest.raises(PermissionError):
        await executor.execute("low", {"text": "hi"}, ctx)
    ctx.permissions = ["skill.execute"]
    with pytest.raises(ApprovalRequired):
        await executor.execute("high", {"text": "hi"}, ctx)
    with pytest.raises(TimeoutError):
        await executor.execute("low", {"text": "hi"}, ctx)
