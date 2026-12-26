# Day 10：对话历史压缩与抽取式摘要

## 目标
在 Day 9 ContextBuilder 基础上，为同一会话构建有界历史摘录与近期原始对话，延长上下文连续性，不额外调用模型、不修改原始消息、不新增数据库表。

## 设计
- API 普通对话、SSE 和内部 run_turn 通过统一的 load_conversation_history 读取当前租户、当前用户、当前会话的最近 100 条 user/assistant 消息，按消息 ID 升序组成历史。其他角色和其他资源不进入上下文。
- Runtime 不再把历史提前丢弃至 20 条，而是传递最多 100 条。ContextBuilder 最多保留 20 条最近原始消息，尽量以完整问答轮次裁剪。
- 较早和超预算剔除的消息可生成抽取式摘要：优先包含显式用户偏好、要求、数字、预算等的句子，再考虑普通用户内容与助手内容；按原时间顺序呈现，保留角色标记，超长摘录显示省略号。
- 摘要目标不超过 `LLM_HISTORY_SUMMARY_TOKENS`、可用输入空间的四分之一及实际剩余预算。为摘要预留空间时至少保留最近两条原始消息（若它们本身就超预算，则仍按原预算裁剪）。没有可用摘要时恢复原裁剪结果。
- 摘要作为独立历史数据消息加入模型输入；系统提示附加固定的参照规则，不把摘录内容拼接为系统指令。预算包含摘要、附加提示、原始历史、当前输入与原系统提示。
- 修复 Day 9 模型输出预算：默认模型输出上限使用 LLM_OUTPUT_RESERVE_TOKENS；Agent 更大的 max_tokens 参数会增加输出预留；输入与输出预留不兼容时拒绝执行。
- context_usage 增加 summarized_history_messages。dropped_history_messages 仍表示未保留为完整消息的数量（包含已摘录的消息），不是数据库删除量。

## 配置
```env
LLM_CONTEXT_WINDOW_TOKENS=8192
LLM_OUTPUT_RESERVE_TOKENS=1024
LLM_HISTORY_SUMMARY_TOKENS=512
```
最后一个值为 0 时关闭摘要。默认值已在 Settings 中定义，无需改动本地 .env。新设置合法范围 0–4096。

## 边界
这是请求时重新构建的轻量抽取式摘要，不是 LLM 语义摘要、持久化滚动摘要或全量历史记忆。超出最近 100 条的更早消息、本次未选中的内容或长句截断部分可能丢失于模型上下文，数据库原始历史不受影响。关键词启发式不能保证保留所有事实或抵御所有提示注入。Token 仍是 Day 9 字符估算，不计供应商精确分词和消息包装开销。没有新增模型调用、第三方依赖、数据库迁移或 API 字段。

## 验收（从项目根目录执行）
```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_day10_context.py tests/test_agent_context.py tests/test_agent_runtime.py tests/test_p0_acceptance.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

本次在可用测试环境验证上下文、Runtime（含真实 LangGraph + 模型替身）、配置、迁移链测试，相关的 63 项通过；加上其他可运行的 Memory、Policy、冒烟检查测试，共 87 项通过；由于 pytest-asyncio 不可用，已有 Runtime 协程测试使用临时 asyncio.run 测试钩子执行。数据库集成测试新增一项（租户、用户、会话、角色和数量限制；普通/SSE 路由），但 SQLAlchemy 等依赖不全，未在当前环境运行。全量收集时 tests/test_database.py、tests/test_health.py、tests/test_identity.py、tests/test_p0_acceptance.py、tests/test_rbac.py、tests/test_security.py 因缺少依赖无法运行。完整回归请使用本机已安装依赖的虚拟环境。

## Git
```powershell
Set-Location ..
git status --short
git add .env.example backend/app/agents/context.py backend/app/agents/history_summary.py backend/app/agents/model_manager.py backend/app/agents/nodes.py backend/app/agents/runtime.py backend/app/api/routes/conversations.py backend/app/core/config.py backend/app/services/agent_service.py backend/app/services/conversation_history.py backend/tests/test_day10_context.py backend/tests/test_agent_runtime.py backend/tests/test_p0_acceptance.py docs/DAY10.md
git diff --cached --stat
git commit -m "day10: compress conversation history with bounded summaries"
git push origin main
```
