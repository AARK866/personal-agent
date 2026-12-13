
# Redis Key 设计

统一前缀：`pa:{env}:{domain}:{tenant_id}:{user_id}:{resource_id}`

| Key | Type | TTL | 用途 |
|---|---|---:|---|
| pa:session:{tenant}:{user}:{session} | HASH | 2h | 会话上下文缓存 |
| pa:memory:short:{tenant}:{user} | LIST | 24h | 最近对话窗口 |
| pa:agent:context:{tenant}:{user}:{agent} | HASH | 2h | Agent 上下文 |
| pa:task:status:{task} | HASH | 7d | 任务状态投影 |
| pa:task:lock:{task} | STRING | 120s | Worker 租约锁 |
| pa:task:retry:{task} | STRING | 7d | 重试计数 |
| pa:approval:{approval} | HASH | 24h | 审批状态缓存 |
| pa:ratelimit:{tenant}:{user} | STRING | 60s | 用户限流 |
| pa:mcp:tools:{server} | HASH | 10m | MCP 工具发现缓存 |
| pa:stream:task:{task} | STREAM | 7d | 任务事件短期流 |

Redis 不是业务事实数据库。任务、审批、审计和长期记忆必须持久化到 PostgreSQL。分布式锁使用 token compare-and-delete，并设置租约续期。
