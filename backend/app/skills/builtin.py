from datetime import datetime, timezone
from app.skills.registry import SkillDefinition, skill_registry

async def current_datetime(timezone_name: str = "UTC"):
    from zoneinfo import ZoneInfo
    try:
        tz = timezone.utc if timezone_name == "UTC" else ZoneInfo(timezone_name)
    except (KeyError, ValueError, OSError):
        raise ValueError("Invalid time zone") from None
    return {"datetime": datetime.now(tz).isoformat(), "timezone": str(tz)}

async def text_statistics(text: str):
    return {"characters": len(text), "words": len(text.split()), "lines": len(text.splitlines())}

def register_builtin_skills():
    definitions = [
        SkillDefinition("current_datetime", "获取当前时间", {
            "type": "object", "properties": {"timezone_name": {"type": "string", "default": "UTC", "minLength": 1, "maxLength": 128}},
            "additionalProperties": False}, current_datetime, "low"),
        SkillDefinition("text_statistics", "统计文本字符、词数和行数", {
            "type": "object", "properties": {"text": {"type": "string", "maxLength": 20000}},
            "required": ["text"], "additionalProperties": False}, text_statistics, "low"),
    ]
    for item in definitions:
        if item.name not in [x.name for x in skill_registry.list()]:
            skill_registry.register(item)

register_builtin_skills()
