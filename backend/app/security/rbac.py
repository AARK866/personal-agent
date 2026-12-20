"""Explicit, application-owned permission catalog (no client-defined wildcards)."""

PERMISSIONS = {
    "agent.read": "查看 Agent 与运行记录",
    "agent.create": "创建 Agent",
    "agent.manage": "配置 Agent 团队",
    "agent.execute": "执行 Agent",
    "conversation.read": "查看会话、消息与事件",
    "conversation.create": "创建会话",
    "conversation.write": "发送消息或流式对话",
    "memory.read": "查看或搜索记忆",
    "memory.write": "创建、修改或遗忘记忆",
    "task.read": "查看任务与事件",
    "task.create": "提交任务",
    "skill.read": "查看技能",
    "skill.register": "注册租户技能",
    "skill.execute": "调用技能",
    "mcp.read": "查看 MCP 服务与工具目录",
    "mcp.register": "注册 MCP 服务",
    "mcp.execute": "调用 MCP 工具",
    "tool.read": "查看工具执行记录",
    "tool.execute": "提交工具执行请求",
    "automation.read": "查看自动化",
    "automation.write": "创建、启停或删除自动化",
    "approval.read": "查看审批",
    "approval.decide": "审批决定（另需管理角色）",
    "audit.read": "查看审计（另需管理角色）",
    "rbac.read": "查看权限配置（另需管理角色）",
    "rbac.manage": "管理角色与权限（另需 admin 角色）",
    "acl.read": "查看本人 ACL 配置",
    "acl.write": "管理本人 ACL 配置",
}

ADMIN_ROLES = ("admin", "security_admin")
RESERVED_ROLES = frozenset(ADMIN_ROLES)


def has_permissions(granted, *required: str) -> bool:
    """All requested capabilities must be known and explicitly granted.

    Existing bootstrap '*' represents all catalog permissions, not ownership
    or cross-tenant access. Partial wildcard strings are never expanded.
    """
    if not required or any(code not in PERMISSIONS for code in required):
        return False
    values = set(granted)
    return "*" in values or set(required).issubset(values)
