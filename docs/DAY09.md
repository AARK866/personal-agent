# Day 09：上下文管理与模型管理

## 今日目标

为 Day 8 的统一 Agent Runtime 增加统一上下文预算和安全的模型配置解析，不引入数据库迁移或新的运行时依赖。

## 今日改动

- `backend/app/agents/context.py`
  - 新增统一 ContextBuilder。
  - 使用依赖无关的 token 估算器（CJK 字符逐字计数，其他字符按每 4 字符约 1 token 估算）。
  - 按 `LLM_CONTEXT_WINDOW_TOKENS - LLM_OUTPUT_RESERVE_TOKENS` 计算输入预算。
  - 超预算时优先丢弃最旧的完整 user/assistant 轮次，不截断当前用户输入或 System Prompt。
  - 如果 System Prompt 与当前输入本身超过预算，明确失败，不静默截断。
- `backend/app/agents/prompts.py`
  - 集中管理默认 System Prompt 与回退规则。
- `backend/app/agents/model_manager.py`
  - 统一模型构建入口。
  - 允许 Agent 配置覆盖 `model`、`temperature`、`max_tokens`。
  - API Key、Base URL、Provider 和 timeout 只从服务端全局配置读取；未知字段拒绝，避免 Agent 配置注入凭证或任意 URL。
- `backend/app/agents/runtime.py`、`state.py`
  - 将 Agent 的 `model_config_json` 通过执行输入传入 LangGraph State。
- 对话、内部 Service 和 Celery Task 入口均传递对应 Agent 的模型配置。
- `.env.example` 增加上下文窗口和输出预留 Token 配置。
- 新增 `tests/test_agent_context.py`，覆盖 Token 估算、历史裁剪、超预算拒绝、模型配置 allowlist 和全局密钥边界。

## 配置说明

```env
LLM_CONTEXT_WINDOW_TOKENS=8192
LLM_OUTPUT_RESERVE_TOKENS=1024
```

输入预算 = 上下文窗口 - 输出预留。Token 估算是保守的本地规划估值，不等同于所有模型供应商的精确 tokenizer；生产环境应根据实际模型上下文窗口配置参数，并在后续接入供应商 tokenizer 时替换估算器。

Agent 的 `model_config_json` 只允许：

```json
{"model":"deepseek-chat","temperature":0.2,"max_tokens":2048}
```

不允许在 Agent 配置中设置 `api_key`、`base_url` 或 provider。

## 验收命令

```powershell
Set-Location .\backend
python -m pytest tests/test_agent_context.py -q
python scripts/validate_static.py
python -m compileall -q app tests
```

如果本机虚拟环境已安装项目依赖，再运行完整回归：

```powershell
python -m pytest tests -q
```

## 本日边界

- 不新增数据库表或 Alembic migration。
- 不实现自动摘要、历史摘要持久化或跨会话记忆检索。
- 不保证字符估算与供应商 tokenizer 完全一致。
- 未配置模型 API Key 时，模型构建仍会安全失败。

## Git 提交建议

```powershell
git add .env.example backend/app/agents backend/app/core/config.py backend/app/api/routes/conversations.py backend/app/services/agent_service.py backend/app/tasks/jobs.py backend/tests/test_agent_context.py backend/tests/test_agent_runtime.py docs/DAY09.md
git commit -m "day09: add context budgeting and model management"
git push origin main
```
