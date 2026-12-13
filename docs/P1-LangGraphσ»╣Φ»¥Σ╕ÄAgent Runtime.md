
# P1：对话与 LangGraph Agent Runtime

## 目标
实现对话持久化、AgentState、Graph 节点编排和任务事件流。

## 状态模型
`backend/app/agents/state.py` 定义 tenant/user/conversation、输入、意图、记忆、计划、Agent 结果、风险、审批和最终响应字段。

## 节点职责
- context：加载可信用户上下文。
- memory：获取用户记忆（P2 接入）。
- intent：识别任务类型。
- planner：生成结构化计划。
- supervisor：选择专业 Worker。
- worker：执行具体任务。
- aggregation：合并结果。
- safety：检查风险策略。
- response：生成最终答复。

## Checkpoint
生产环境使用 `langgraph-checkpoint-postgres` 的 AsyncPostgresSaver，使用独立 `thread_id`，并确保 checkpoint 表完成初始化。当前工程 graph 使用内存编译器仅用于本地冒烟演示，不能用于生产恢复。

## SSE
前端通过事件流展示 task.started、agent.planning、tool.started、approval.required、task.completed。SSE 断线不能影响任务本身；事件需要持久化并支持 Last-Event-ID 重放。

## 验收
- 对话消息可持久化。
- Graph 输入输出符合 AgentState。
- 同一 thread 可恢复 checkpoint。
- 任务事件可被前端消费。
