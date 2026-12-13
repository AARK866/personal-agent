# Personal Agent Platform — P0/P1 可运行交付

## 本次范围
- P0：配置、PostgreSQL、Alembic、租户/用户/角色/用户角色关系、JWT 登录、当前用户接口、管理员初始化。
- P1：Agent 默认实例、会话创建/列表、消息持久化、LangGraph Runtime、真实 OpenAI 兼容模型调用、SSE Token 流式输出、历史消息加载。

## 1. 环境要求
- Python 3.11+
- Node.js 20+
- Docker Desktop / Docker Engine
- DeepSeek 或其他 OpenAI-compatible API Key

## 2. Docker 启动（推荐）
```bash
cp .env.example .env
# 编辑 .env：设置强随机 SECRET_KEY / JWT_SECRET_KEY、DEFAULT_ADMIN_PASSWORD、LLM_API_KEY
docker compose up -d --build
```
API 容器启动时会自动执行 Alembic migration、bootstrap 管理员与默认个人助理。
- Web: http://localhost:8080
- API Docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

登录默认租户编码为 `demo`，用户名为 `admin`，密码为 `.env` 中 `DEFAULT_ADMIN_PASSWORD`。

## 3. 本机开发启动
先启动 PostgreSQL（需启用 pgvector 扩展）：
```bash
docker compose up -d postgres redis rabbitmq
cp .env.example .env
# 本机 .env 的 DATABASE_URL 使用 localhost，并填写 LLM_API_KEY
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
alembic upgrade head
python scripts/bootstrap_admin.py
uvicorn app.main:app --reload --port 8000
```
另开终端：
```bash
cd frontend
npm install
npm run dev
```
访问 http://localhost:5173。

## 4. API 主链路
1. `POST /api/v1/auth/login`：租户编码、用户名、密码换取 JWT。
2. `GET /api/v1/auth/me`：验证 Token 并返回当前身份。
3. `POST /api/v1/conversations`：创建个人助理会话（无 agent_id 时自动绑定默认 Agent）。
4. `GET /api/v1/conversations`：获取当前用户会话列表。
5. `GET /api/v1/conversations/{id}/messages`：获取持久化消息历史。
6. `POST /api/v1/conversations/{id}/stream`：SSE 流式发送消息；事件类型 `token`、`completed`、`error`、`done`。
7. `POST /api/v1/conversations/{id}/messages`：非流式调用接口，适合 API 调试。

## 5. SSE 事件协议
```text
event: token
data: {"content":"你好"}

event: completed
data: {"conversation_id":1}

event: done
data: {}
```
异常时返回 `event: error`，data 中包含 message。前端使用 fetch + ReadableStream，因为原生 EventSource 不支持自定义 Authorization Header。

## 6. 模型兼容配置
`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 使用 LangChain ChatOpenAI 的 OpenAI-compatible 接口：
- DeepSeek：`https://api.deepseek.com/v1` + `deepseek-chat`
- 其他兼容服务：填写供应商要求的 Base URL、Key 和模型名。
没有配置 Key 时，服务会明确报错，不会返回伪造的 Agent 回复。

## 7. 数据与安全说明
- 用户查询始终附带 `tenant_id` 和 `user_id` 条件；不能仅依赖前端传入租户 ID。
- JWT 中包含用户、租户、角色和过期时间；当前用户从数据库二次校验账号状态。
- RBAC 使用 `user_roles` 关联用户与角色，不再把租户下所有角色错误地授予每个用户。
- 默认管理员密码仅用于首次启动，生产环境必须修改；建议后续增加密码修改、refresh token、登录限流和 MFA。
- P1 流式接口会先保存用户消息，模型成功后保存 assistant 消息；若流中断，用户消息仍保留，assistant 消息不会写入半截内容。
- LangGraph 当前实现为单节点 LLM Runtime；持久化 checkpointer、Memory 注入、工具调用、多 Agent 和异步任务分别属于后续 P2-P5。

## 8. 验收清单
- [ ] `docker compose up -d --build` 所有服务健康
- [ ] `/health` 返回 healthy
- [ ] 登录后 `/auth/me` 返回当前用户和角色
- [ ] 无 Token 请求会话 API 返回 401
- [ ] 新建会话成功并绑定 personal-default Agent
- [ ] 发送消息后前端逐 token 显示回答
- [ ] 刷新页面后会话和完整消息历史仍存在
- [ ] 用户 A 无法访问用户 B 的会话 ID
- [ ] 不配置模型 Key 时返回明确错误，而非假回复
