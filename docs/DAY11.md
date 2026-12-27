# Day 11：SSE 流式对话与会话生命周期

## 今日范围

- 保留 Day 10 Runtime 和摘要机制。将轻量 Runtime 事件类型移至 `app/agents/events.py`，旧 Runtime 导入方式继续可用。
- SSE 统一事件序列：`token` → `completed` → `done`；失败时为可选 token → `error` → `done`。completed 只在完整答案成功提交后发送，包含 conversation_id、run_id、user_message_id、assistant_message_id；done 额外包含 status。取消或连接断开不再主动向断开的连接发事件。
- 持续监听 ASGI disconnect（包括首个 token 之前），取消执行并关闭异步生成器。发送通道失效时也释放生成器。
- 普通对话、流式对话、内部 run_turn 共用用户消息和完整助手消息的持久化函数。用户消息先提交，完整回复关联 reply_to 和 run_id（已有 metadata JSON），失败/取消时不将部分回答写入数据库。更新会话标题及最近活动时间。
- 可选 Memory 提取在回复提交后执行，失败不改变已保存回复的成功状态。SSE completed 之后、done 之前执行；若客户端断开，尚未完成的 Memory 处理可能被取消。
- 新增游标分页接口，按 tenant_id、user_id、conversation_id 过滤；原 GET /messages 数组返回保留。
- 前端支持停止生成、卸载时取消 fetch、加载更早消息、UTF-8 分块解析、CRLF、错误及异常 EOF 检测，生成/分页期间不切换会话。结束后重新读取数据库记录（失败时提示未同步），不自动重发 POST。

## 分页接口

```http
GET /api/v1/conversations/{id}/messages/page?limit=30
GET /api/v1/conversations/{id}/messages/page?limit=30&before_id=100
```

limit 范围 1–100，默认 30；before_id 为上一页最早消息 ID，必须为正整数。响应 items 在页内按 ID 升序，has_more 与 next_before_id 用于下一次加载旧页。完整旧接口仍可用；新前端仅调用分页接口。

## SSE 事件示例

```text
event: token
data: {"content":"你好"}

event: completed
data: {"conversation_id":1,"run_id":"run-example","user_message_id":2,"assistant_message_id":3}

event: done
data: {"status":"completed"}
```

失败时 error 包含安全的 code、message 与 user_message_id，done.status 为 failed，不发送 completed。网络断开前后可能恰逢数据库提交：无需假设成功或失败，以重新读取消息为准。取消是协作式的，不能保证供应商已接收的模型请求或已提交的事务被撤销。

## 验收命令（Windows PowerShell，从项目根目录）

```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_day11_stream.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py

Set-Location ..\frontend
npm install
npm run build
# Node.js 24：直接运行 TS 流式解析模块的测试
node --test tests/chat-stream.test.mjs
```

实测：后端 Day 11 SSE 专项 15 项全部通过；可运行后端回归 102 项全部通过；前端解析 8 项通过，Vue TypeScript 与 Vite 生产构建通过。当前环境 SQLAlchemy、pytest-asyncio 等后端依赖不全，安装依赖超时，数据库/Health/Identity/P0/RBAC/Security 六个测试文件未能运行；P0 中新增两项数据库集成测试待本机执行。部分既有 Runtime 异步测试使用临时 asyncio.run 测试钩子（不在补充包中）。构建存在项目原有的模块分块大小提示。

## 本日边界

无新增数据库迁移、依赖或外部模型联调。没有增加分布式多客户端并发锁、持久化运行状态、自动重试、断点续传或跨进程取消。旧 GET /messages 仍是全量接口以保持兼容，前端使用新有界分页入口。加载结束后同步最新页，先前已展开的更早页可按需再次加载。

## 提交

```powershell
Set-Location ..
git status --short
git add backend/app/agents/events.py backend/app/agents/runtime.py backend/app/api/routes/conversations.py backend/app/services/chat_stream.py backend/app/services/conversation_turn.py backend/app/services/agent_service.py backend/tests/test_day11_stream.py backend/tests/test_p0_acceptance.py frontend/src/api/chat-stream.ts frontend/src/api/index.ts frontend/src/views/Chat.vue frontend/tests/chat-stream.test.mjs docs/DAY11.md
git diff --cached --stat
git commit -m "day11: improve SSE lifecycle and conversation pagination"
git push origin main
```
