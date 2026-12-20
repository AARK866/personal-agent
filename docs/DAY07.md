# Day 07：P0 核心模块集成验收

## 本日范围

基于 Day 1～6 的逐日补充包，完成第一阶段基础工程、身份认证、RBAC 与 Agent 会话入口的统一验收。保持现有 API 路径、数据库结构和依赖不变。仅在测试数据库写入测试用户、权限、会话和消息。

| 文件 | 变更 |
|---|---|
| backend/scripts/bootstrap_admin.py | 将管理员初始化拆成可复用、由调用方控制事务的函数；异常退出时整笔回滚；拒绝停用租户和停用管理员；保留已有密码及 Agent 配置；发现重复默认 Agent 时明确失败 |
| backend/scripts/smoke_p0.py | 只读式实机 HTTP 冒烟脚本；检查健康、就绪、未登录拒绝、真实登录、身份/权限、默认 Agent、会话列表、角色列表 |
| backend/app/api/routes/conversations.py | 模型运行失败时非流式 502、流式 error + done；不把供应商异常原文返回给客户端，路由日志只记异常类型；保留已有失败时仅用户消息落库的行为 |
| backend/tests/test_p0_acceptance.py | 9 个集成验收用例：真实 FastAPI/JWT/ORM/LangGraph，外部模型使用测试替身 |
| backend/tests/test_smoke_p0.py | 16 个冒烟脚本用例：URL 边界、状态码、降级状态、成功路径、敏感内容不输出 |
| docker-compose.yml | API 容器 healthcheck 使用 /ready 而非 /health；依赖不可用时 /ready 返回 503 |
| docs/DAY07.md | 本说明 |

## 验收链路

1. 空测试库初始化租户、管理员、角色、授权及默认 Agent。
2. 重复初始化只补齐缺失关联，不重置现有密码/配置；停用身份不恢复授权；冲突失败时整个初始化事务回滚。
3. 真实登录 API 签发 JWT，/auth/me 查询数据库身份及当前权限。
4. 普通用户未授予权限前访问业务接口返回 403；管理员创建角色、授权并分配给同租户用户后允许读取自己的资源；撤销角色以后旧 Token 下一次请求立即失权。
5. 两个租户的管理员均只能读自己的私有 Agent、会话和审计日志；不能管理对方租户用户或角色。
6. 调用真实 LangGraph 最小图的非流式及 SSE 接口，保存完整用户/assistant 消息；测试外部模型边界使用 FakeListChatModel，不要求 API Key。
7. 验证模型执行失败的响应：不暴露底层异常内容，不写入伪造 assistant 回复，之前已经提交的用户输入仍保留。
8. 另提供实际服务冒烟入口，验证 PostgreSQL 与 Redis 可用、管理员初始化、认证及读取接口。

## Windows 自动化验收

从 Day 6 项目根目录覆盖解压；不要覆盖用户本地 .env、数据库、.venv、.git。已安装 Day 4 dev 依赖时不需要执行 pip install 或数据库迁移。

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise\backend"
& ".\.venv\Scripts\python.exe" -m pytest tests/test_p0_acceptance.py tests/test_smoke_p0.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

本次预期：专项 25 passed，全量 130 passed，静态检查 PASS。自动化集成使用隔离 SQLite 临时库及外部模型替身；测试不连接本机配置的真实数据库，不启动 Docker/Redis/Celery，不需要模型密钥。其中 smoke CLI 测试使用 HTTPX MockTransport，未执行真实部署环境联调。

## 可选：你本机的真实开发环境验收

前置条件：已经配置开发库 PostgreSQL/pgvector、Redis、正确的项目根目录 .env，并完成 Day 3 的迁移。请不要在生产库运行初始化。以下命令从 backend 目录执行：

```powershell
& ".\.venv\Scripts\python.exe" -m alembic current
# 只有尚未初始化的开发库才需运行下一行；已初始化的可以跳过
& ".\.venv\Scripts\python.exe" -m scripts.bootstrap_admin
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另开 PowerShell：

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise\backend"
& ".\.venv\Scripts\python.exe" -m scripts.smoke_p0 --base-url http://127.0.0.1:8000 --tenant demo --username admin
```

在提示时输入现有管理员密码，不会回显；租户/用户名如与默认值不同请改参数。脚本不会创建会话、写权限、启停账户或调用模型，仅请求认证和读接口；不会自动重置、迁移或修改数据库。脚本默认不走环境代理、不跟随重定向，允许本地回环 HTTP 或 HTTPS 服务地址。任何检查失败就退出非零，输出检查名或状态码，而不输出响应正文/Token/密码。通过时结尾为：

```text
P0 SMOKE: PASS (read-only live API; no model calls)
```

Swagger 地址： http://127.0.0.1:8000/docs 。

若 Docker Compose 已运行，需重新构建/启动 api 服务以应用本日后端代码和 healthcheck；仅在开发环境执行 `docker compose up -d --build api`，不要删除原数据卷。没有真实运行环境时，仅执行上述自动化测试即可。

## 明确边界

- 初始化 CLI 是可信管理员运维入口，不向 HTTP 暴露。仍按配置的用户名补齐 admin 角色和 "*" 授权；不可让普通用户控制其配置。必须单实例串行运行；并发初始化锁、默认 Agent 数据库唯一约束尚未新增。若发现历史重复默认 Agent，脚本回滚并报错，不自动删除原记录。
- 不激活停用身份或覆盖 Agent 原有状态。已有非 active 的默认 Agent 不会自动启用，实机冒烟检查会提示失败。
- production/prod 首次创建管理员时拒绝原内置默认密码；仍需配置足够强的密码和签名密钥，已有密码不会被脚本修改。
- 失败响应统一仅针对会话图执行边界，不代表所有工具、MCP 或框架内部日志均已脱敏。
- 不新增生产 DB 迁移、不新增运行时依赖。SQLite 测试是应用层验收，未验证真实 PostgreSQL DDL、pgvector、Redis/RabbitMQ、Celery 并发调度、实机 SSE 时序或外部 LLM 联调。未运行前端构建或生产压测。

## Git 提交

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise"
git status --short
git add backend/scripts/bootstrap_admin.py backend/scripts/smoke_p0.py backend/app/api/routes/conversations.py backend/tests/test_p0_acceptance.py backend/tests/test_smoke_p0.py docker-compose.yml docs/DAY07.md
git diff --cached --stat
git commit -m "day07: complete P0 integration acceptance and smoke checks"
git push origin main
```

先检查暂存区无无关改动，绝不提交本机 .env、真实凭据、虚拟环境或数据库数据。尚未替用户进行 Git 推送。

## Day 08 预告

P1 Agent Runtime：梳理并统一 Agent 执行入口、状态输入输出及 LangGraph 节点接口，逐步增强运行时可观测性与失败处理。
