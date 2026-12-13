# Personal Agent Platform — Enterprise P0-P7

本项目按 P0-P7 阶段建设企业级 Personal Agent 平台。

- P0-P1：基础身份、租户、登录、对话、LangGraph Runtime、SSE
- P2：Memory Engine（pgvector、混合检索、RRF、记忆提取/更新/遗忘）
- P3：Skill Registry、JSON Schema 执行校验、MCP Gateway
- P4：Multi-Agent 专家并发协作与汇总
- P5：Celery Task Engine、幂等、重试、Automation 周期调度
- P6：风险分级、Human Approval、Audit Log
- P7：健康检查、Prometheus Metrics、Docker Compose、Nginx SSE

启动与验收请看：
- `README-P0-P1.md`
- `docs/P2-P7-完整功能实现手册.md`
- `docs/P2-P7-API验收清单.md`

注意：这是企业级可扩展 MVP 代码，不应在未执行环境验收、安全评审和压测前直接视为生产就绪。


## 静态检查

```bash
cd backend
python scripts/validate_static.py
```

该脚本使用 Python 标准库检查后端语法、pyproject TOML、Alembic revision chain 和交付文件；它不替代 Docker 构建、数据库迁移、API 集成测试和前端构建。

## 30 天迭代
每日完成一个可独立验收的增量，并单独提交 Git。Day 1 的范围、验收命令和提交建议见 `docs/DAY01.md`。
