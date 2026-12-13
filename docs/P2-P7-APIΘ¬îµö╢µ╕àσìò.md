# P2—P7 API 与验收清单

| 阶段 | 接口/能力 | 预期 |
|---|---|---|
| P2 | POST /memories | 保存记忆并生成 embedding（有 Key 时） |
| P2 | POST /memories/search | 关键词 + 向量 RRF 检索 |
| P2 | PUT/DELETE /memories/{id} | 版本更新 / 遗忘 |
| P2 | 对话流程 | 检索记忆注入上下文，对话后提取长期记忆 |
| P3 | GET /skills | 返回 JSON Schema 与风险级别 |
| P3 | POST /skills/{name}/execute | 校验 schema 和用户上下文后执行 |
| P3 | POST /mcp/servers | 校验 endpoint 并注册服务 |
| P3 | GET /mcp/servers/{id}/tools | 连接 MCP 并列出工具 |
| P3 | POST /mcp/servers/{id}/tools/call | 仅放行只读工具 |
| P4 | POST /agents/{id}/team | 建立主从 Agent 关系 |
| P4 | POST /agents/{id}/run | 并发专家执行 + 主 Agent 汇总 |
| P4 | GET /agents/runs | 查看历史运行 |
| P5 | POST /tasks | 创建任务、幂等去重、投递 Celery |
| P5 | GET /tasks/{id} | 状态、结果、事件时间线 |
| P5 | POST /automations | 创建周期规则 |
| P5 | Celery Beat | 每 30 秒扫描并派发到期任务 |
| P6 | POST /tool-executions | 风险分级、必要时创建审批 |
| P6 | POST /approvals/{id}/approve | 审批并记录审计 |
| P6 | GET /audit-logs | 管理员审计查询 |
| P7 | GET /health /ready | 依赖健康与就绪状态 |
| P7 | GET /api/v1/metrics | Prometheus 指标 |

## 安全验收
- 每个个人资源 API 都必须校验 tenant_id 和 user_id。
- 修改其他用户的 memory/task/automation/agent ID 应返回 404。
- MCP endpoint 不允许指向非公网地址（localhost 开发例外）。
- 未授权用户访问 audit logs 应返回 403。
- 未审批的 L3/L4 工具不能执行副作用。
- Task 使用相同 Idempotency-Key 重复提交不得创建重复记录。
