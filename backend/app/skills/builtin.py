from datetime import datetime, timezone
from app.skills.registry import SkillDefinition, skill_registry

async def current_datetime(timezone_name: str = "UTC"):
    from zoneinfo import ZoneInfo
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = timezone.utc
    return {"datetime": datetime.now(tz).isoformat(), "timezone": str(tz)}

async def text_statistics(text: str):
    return {"characters": len(text), "words": len(text.split()), "lines": len(text.splitlines())}

def register_builtin_skills():
    definitions = [
        SkillDefinition("current_datetime", "获取当前时间", {
            "type": "object", "properties": {"timezone_name": {"type": "string", "default": "UTC"}},
            "additionalProperties": False}, current_datetime, "low"),
        SkillDefinition("text_statistics", "统计文本字符、词数和行数", {
            "type": "object", "properties": {"text": {"type": "string"}},
            "required": ["text"], "additionalProperties": False}, text_statistics, "low"),
    ]
    for item in definitions:
        if item.name not in [x.name for x in skill_registry.list()]:
            skill_registry.register(item)

register_builtin_skills()
