# Day 08：P1 Agent Runtime 统一执行入口

## 本日目标

基于 Day 01～07 的代码包，进入 P1 的运行时建设。将普通对话、SSE 流式对话、后台 Agent/Automation 任务及旧的内部 run_turn 入口统一到现有 LangGraph 单轮推理引擎，避免重复拼装图状态及不同的成功判定。保留此前的 FastAPI 路由、JWT/RBAC、租户资源过滤、会话消息/任务数据结构和 Alembic 迁移链。本日不新建依赖、不改数据库。

## 文件变更

| 文件 | 内容 |
|---|---|
| backend/app/agents/runtime.py | 新增统一执行入口、强类型输入/结果、token 事件、图状态转换、运行标识、生命周期日志与稳定错误类别 |
| backend/app/agents/state.py | 细化 AgentState：run_id、tenant/user/agent、conversation/task、history、final_result、execution_status |
| backend/app/agents/nodes.py | 从模型返回中提取纯文本；不将工具、推理或其他非文本块字符串化 |
| backend/app/api/routes/conversations.py | 共用会话权限/归属检查、历史和记忆准备；非流式/流式走同一个 Runtime |
| backend/app/tasks/jobs.py | 后台任务复用 Runtime；空结果不标记成功；成功后清理旧错误；任务错误保存统一安全摘要 |
| backend/app/services/agent_service.py | 旧内部 run_turn 同样复用 Runtime；校验权限与会话、Agent 归属，不再返回伪造成功文案 |
| backend/tests/test_agent_runtime.py | 新增 28 个运行时专项用例 |
| backend/tests/test_rbac.py | 适配既有测试图替身契约，并新增后台失败/重试、内部入口、部分流失败三个用例 |
| docs/DAY08.md | 本说明 |

## 运行架构

```mermaid
flowchart TD
  A[普通消息 API] --> D[调用方权限和资源检查]
  B[SSE API] --> D
  C[Celery Worker] --> D
  S[旧 run_turn 内部入口] --> D
  D --> E[ExecutionInput]
  E --> F[AgentRuntime invoke 或 stream]
  F --> G[构造 AgentState 和 run_id]
  G --> H[LangGraph response node]
  H --> I[ChatOpenAI 模型]
  I --> J[统一结果或异常]
  J --> K[调用方持久化消息或任务事件]
  J --> L[生命周期日志]
```

- 平台层负责身份权限、资源范围、上下文/记忆读取、持久化与 HTTP/Celery 协议。
- Runtime 不操作数据库，不决定授权，不接受客户端直接构造 graph state，不负责创建任务/调用工具。
- LangGraph 继续用原有编译缓存与单 response 节点，不在 Day 8 引入新的 Loop、Checkpointer 或多 Agent DAG。
- Multi-Agent team 的编排以及记忆提取模型仍使用原机制，计划在对应 P2/P4 阶段演进。本次统一的是现有单轮 LangGraph 入口，不声称所有 LLM 调用均已重构。

## 输入输出契约

`ExecutionInput` 由可信服务/Worker 根据已验证的数据构造：必填正整数 tenant_id、user_id，agent_id 可选；conversation_id 与 task_id 必须且只能提供一个；user_input 1～20000 字符，system_prompt 可选；history 为不可变消息序列（仅 user/assistant）。输入禁止额外字段，禁止伪造执行结果/状态；向图传入独立的新字典和最近 20 条历史，不修改原输入对象。

每次 invoke 或 stream 生成新的 UUID run_id，图配置 thread_id 使用 tenant、user 和 conversation/task 共同组成的范围标识。它只用于运行上下文命名，当前没有 LangGraph Checkpointer，因此不是持久恢复凭据。不同并发调用的 run_id 不同。

`AgentState` 中的 execution_status 初始为 running，response 节点返回 completed 与 final_result。Runtime 只有在图明确完成且答案是非空白字符串时才产生 ExecutionResult（run_id、answer、status=completed、elapsed_ms）。不允许用“任务已处理”等伪造答复作为成功默认值。

生命周期统一写入应用日志：running / completed / failed / cancelled、run_id、scope、elapsed_ms、reason。不记录提示词、历史、回答、凭据及供应商异常原文。Runtime 的 completed 表示图执行完成，不代表数据库事务提交成功；调用方继续负责业务持久化。Graph 的 error/取消不伪造 completed 状态。没有新增 run 表、日志服务或分布式 Trace。

## 非流式、SSE

- `invoke()` 直接运行图，返回一个统一结果；模型失败转换为稳定 RuntimeExecutionError，取消异常原样向上传播。
- `stream()` 使用现有 LangGraph messages + updates 模式：只转发 response 节点的 assistant 文本，图更新提供最终答复。排除非文本块、其他节点及 HumanMessage；无 token 但有有效最终答复时提供一次完整 token。若 token 与最终答复不一致，失败并拒绝保存半截回答，不自动补造或重复 token。
- 公开 SSE 协议不变：token / completed / done，失败为 error / done（可能已产生临时 token）；只有最终验证成功并保存 assistant 消息后才发 completed。用户消息仍会先入库；错误/断开时不会保存未完成的回答。取消执行或关闭消费端会释放内部图流，不等于能强制取消所有远端模型计算。
- 原 HTTP JSON 路径、状态码及字段不变。模型图失败仍为 502 与安全提示。run_id 当前内部日志使用，未加入公开响应。
- 保留 Day 6 记忆读写权限判定；历史或记忆过滤仍在调用方，Runtime 不扩大资源权限。

## 后台任务

保留现有任务权限重查、agent 归属判断和 Celery 重试政策。失败的图结果进入 failed、增加 retry_count、清除 result_data；错误摘要不保存供应商异常原文；成功重试清除旧 error_message 并持久化有效 answer。本日没有改变既有最高重试次数、几条任务重复投递的并发处理、任务取消/断点恢复或调度可靠性。这些属于后续任务阶段。

## Windows 验收

解压本日 ZIP 到项目根目录；仅覆盖包内指定文件，不覆盖本地 .env、.venv、数据库文件、.git。已安装 Day 4 dev 依赖，无需 pip install。

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise\backend"
& ".\.venv\Scripts\python.exe" -m pytest tests/test_agent_runtime.py tests/test_rbac.py tests/test_p0_acceptance.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

交付环境实际结果：新 Runtime 专项 28 passed；与 Day 7 相比新增 31 个用例，全量 161 passed（30.71s），静态检查 PASS。使用真实 FastAPI、JWT、SQLAlchemy SQLite 隔离库、真实 LangGraph + FakeListChatModel 及专项模拟图；测试不需要真实 LLM Key、Redis、Celery Broker、PostgreSQL。本日尚未验证真实供应商不同 SSE 协议、真实部署和并发压测。严格的流式结果一致性在外部模型输出异常时会拒绝完成；真实供应商契约需后续联调。已有 pyproject 版本范围未变，当前测试基于交付环境已安装依赖。

如需实机启动（已运行开发版 PostgreSQL/Redis、配置完成、已迁移和初始化）：

```powershell
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在 http://127.0.0.1:8000/docs 登录后创建会话，分别调用 POST /api/v1/conversations/{id}/messages 或 /stream，传入 {"content":"你好","enable_memory":false}，确认消息历史能够读取完整回答。实际模型调用需要在本地 .env 设置合法模型配置。不要分享真实 Token 和密钥。

## Git

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise"
git status --short
git add backend/app/agents/runtime.py backend/app/agents/state.py backend/app/agents/nodes.py backend/app/api/routes/conversations.py backend/app/tasks/jobs.py backend/app/services/agent_service.py backend/tests/test_agent_runtime.py backend/tests/test_rbac.py docs/DAY08.md
git diff --cached --stat
git commit -m "day08: unify agent runtime and execution state"
git push origin main
```

推送前确认暂存区只有计划中的文件。

## Day 09

P1：会话上下文与模型管理，统一 prompt/context 构造、历史裁剪及上下文预算，进一步完善模型调用配置与测试。
