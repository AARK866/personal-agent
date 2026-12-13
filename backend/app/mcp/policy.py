
from dataclasses import dataclass

@dataclass
class ToolPolicy:
    risk_level: str
    requires_approval: bool
    allowed_roles: tuple[str, ...] = ()

POLICIES = {
    "read": ToolPolicy("L1", False),
    "draft": ToolPolicy("L2", False),
    "send": ToolPolicy("L3", True, ("user", "admin")),
    "delete": ToolPolicy("L4", True, ("admin",)),
    "payment": ToolPolicy("L4", True, ("admin",))
}

def authorize_tool(action: str, roles: list[str]):
    aliases = {"low": "read", "medium": "draft", "high": "send", "critical": "delete"}
    action = aliases.get(action, action)
    policy = POLICIES.get(action, ToolPolicy("L4", True, ("admin",)))
    if policy.allowed_roles and not set(policy.allowed_roles).intersection(roles):
        raise PermissionError("Role is not allowed to invoke this tool")
    return policy
