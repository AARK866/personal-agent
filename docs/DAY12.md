# Day 12：P1 Agent Runtime 阶段整合与验收

## 今日目标

完成 P1 单轮执行、连续上下文、流式协议、异常与超时保护的阶段性验收。不新增数据库迁移、业务依赖或前端功能。

## 改动

- Runtime 使用单一绝对截止时间，覆盖获取图、普通执行和所有流式图事件。每次等待下一事件共用同一截止时间，而不是每个 Token 重置超时。超时作用域不跨越 yield，不会在调用方发送 SSE 或进行数据库工作时意外取消调用方。协作式取消可释放异步生成器；不保证强制中止已发送到外部供应商的请求或同步阻塞代码。
- 模型自身请求超时仍由 LLM_TIMEOUT_SECONDS 管理；SDK 网络超时与 Runtime 超时统一归类为 execution_timeout。总时限对普通聊天、SSE 和使用同一 Runtime 的后台任务单次执行有效，不包括数据库访问、可选 Memory、Celery 重试和独立 Multi-Agent 路径。
- 普通 HTTP 与 SSE 共用安全错误分类，避免返回供应商原始错误信息。RuntimeExecutionError 只允许已定义的错误类别，模型配置的 repr 不显示 API Key。
- 可选 Memory 检索和写入各自使用独立数据库会话和超时；超时或异常不影响主要问答（权限判断仍然保持）。此处仅完善 P1 调用边界，Memory Engine 的检索、去重与数据模型优化将在 P2 实现。
- P1 测试覆盖真实 LangGraph（模型替身）、多轮消息传递、新会话隔离、绝对截止时间、部分回复、客户端 SSE 错误和可选 Memory 超时。
- 新增显式授权的本机联调工具 scripts/smoke_p1.py。

## 配置

```env
LLM_TIMEOUT_SECONDS=90
AGENT_EXECUTION_TIMEOUT_SECONDS=120
CHAT_MEMORY_TIMEOUT_SECONDS=15
```

后两项默认值已内置，不需要覆盖本机 .env；按需手工添加。单位为秒，取正整数；前者上限 3600，后者上限 120。若调整长时限，请同时检查反向代理和客户端的读超时。

| 场景 | 普通 HTTP 状态 | SSE error.code |
|---|---:|---|
| Runtime / 网络超时 | 504 | execution_timeout |
| 上下文预算超限 | 422 | context_budget_exceeded |
| 其他执行失败 | 502 | execution_failed |

SSE 一旦开始仍为 HTTP 200，通过 error → done(status=failed) 传达执行失败；不会保存部分助手消息或发送 completed。用户消息先提交，因此失败时用户输入可能已保存。取消后不自动重试，依 Day 11 客户端同步方式查看实际数据库状态。

## 自动化验收

从原项目根目录执行：

```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_day12_runtime.py tests/test_smoke_p1.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

当前环境实际运行 129 项后端测试通过（其中 Day 12 Runtime 和 smoke 工具 27 项，另有 4 个 unittest 子测试通过）。已有的 8 项前端 SSE 解析测试也通过。静态检查、编译检查和迁移链检查通过。因缺少 SQLAlchemy、pytest-asyncio、JWT 等依赖，数据库、Health、Identity、P0、RBAC、安全六个测试文件未运行；P0 中新增三项数据库/HTTP 集成测试（含两种超时入口）待本机执行。既有无异步 fixture 的 Runtime 协程测试使用临时 asyncio.run 测试钩子执行，该钩子不属于补充包。

## 可选真实服务联调

先启动本地开发 API，确认已有管理员、已初始化默认 Agent、有效 LLM 配置以及足够的测试调用额度。**本命令会创建新的测试会话，并调用配置的模型两次，留下四条测试消息，可能产生费用。仅在确认后执行；不要用于生产数据。**

```powershell
& ".\.venv\Scripts\python.exe" -m scripts.smoke_p1 --base-url http://127.0.0.1:8000 --tenant demo --username admin --execute
```

密码交互式输入；不自动创建 Agent、不写入长期记忆、不打印密码、Token 或模型回答。测试普通对话、SSE 完成事件、流式文本与已保存助手消息一致、前端使用的分页接口；不以模型是否准确答出指定词作为硬验收条件。此脚本在当前环境仅通过 HTTPX MockTransport 测试，尚未连接真实 API 或模型。

手动 UI 验收：打开已启动的开发前端，新建会话，连续发送两次消息；测试停止生成、重新打开会话、加载更早消息，确认完成的回复可以重新读取而未完成回复不会被当作完整记录。

## 阶段边界

P1 已完成代码层集成；真实 PostgreSQL、Redis、Celery、模型供应商和前后端完整部署仍需本机验收。不实现持久化 LangGraph checkpointer、断点续传、精确供应商分词器或跨进程主动取消。P2 将完善长期 Memory 数据与检索能力。

## Git（从项目根目录）

```powershell
git status --short
git add .env.example backend/app/agents/events.py backend/app/agents/model_manager.py backend/app/agents/runtime.py backend/app/api/routes/conversations.py backend/app/core/config.py backend/app/services/chat_stream.py backend/scripts/smoke_p1.py backend/tests/test_day12_runtime.py backend/tests/test_smoke_p1.py backend/tests/test_p0_acceptance.py docs/DAY12.md
git diff --cached --stat
git commit -m "day12: complete P1 runtime deadlines and acceptance"
git push origin main
```
