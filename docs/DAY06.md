# Day 06：RBAC 角色权限与资源隔离

## 基线

基于 Day 1～5 逐日补充包。保留已有数据库、ORM、JWT、管理员初始化及前端接口，不新增依赖或 Alembic revision。今天将已有 role_permissions / user_roles 表从配置层接入业务执行层。

## 核心规则

- 默认拒绝：业务 API 的权限依赖必须显式声明 catalog 中的权限。多项权限需要全部满足。未知权限/任意部分通配符不生效。
- 保留初始化管理员已有的 "*"（仅表示全部目录内能力，不代表跳过租户/资源归属）。普通账户不会自动获权；之前只依赖登录状态的普通用户需要管理员授予角色权限。
- 角色与权限从数据库实时查询，不使用 JWT 中可能过期的角色快照作为授权依据。GET /api/v1/auth/me 新增 permissions 字段，原字段保留。
- 功能权限（RBAC）与资源范围为两层检查：Agent、会话、记忆、任务、MCP 服务等原有私有资源必须同时满足 tenant_id 和 owner/user_id；即使 "*" 也不能直接读取他人的私有资源。
- 动态授权调整从下一次请求或后台任务启动检查生效，不中断已经启动的模型请求或正在执行的流。
- 认证失败 401、功能权限不足 403；资源不在当前作用域时 404。无效的权限编码 422；数据库约束冲突 409。

## 权限目录（28 项）

| 资源 | 权限 |
|---|---|
| Agent | agent.read / agent.create / agent.manage / agent.execute |
| 会话 | conversation.read / conversation.create / conversation.write |
| 记忆 | memory.read / memory.write |
| 任务 | task.read / task.create |
| Skill | skill.read / skill.register / skill.execute |
| MCP | mcp.read / mcp.register / mcp.execute |
| 工具执行 | tool.read / tool.execute |
| 自动化 | automation.read / automation.write |
| 审批 | approval.read / approval.decide |
| 审计 | audit.read |
| 角色权限 | rbac.read / rbac.manage |
| ACL 配置 | acl.read / acl.write |

代码目录为 backend/app/security/rbac.py，以它为准。

## 管理接口（全部位于 /api/v1/access-control）

| Method | 路径 | 权限 |
|---|---|---|
| GET | /permissions | rbac.read + admin 或 security_admin |
| GET | /roles | 同上 |
| POST | /roles | rbac.manage + admin |
| GET | /users | rbac.read + admin 或 security_admin（分页） |
| GET | /users/{user_id}/roles | 同上 |
| POST | /users/{user_id}/roles/{role_id} | rbac.manage + admin |
| DELETE | /users/{user_id}/roles/{role_id} | rbac.manage + admin |
| GET | /role-permissions | rbac.read + admin 或 security_admin |
| POST | /role-permissions | rbac.manage + admin |
| DELETE | /role-permissions/{permission_id} | rbac.manage + admin |
| GET | /acl | acl.read，本人配置 |
| POST / DELETE | /acl（删除使用 /acl/{acl_id}） | acl.write，本人配置 |

管理范围始终限制在调用方租户。管理员创建自定义角色、授予目录中的权限并分配给现有用户；普通角色不能自行给自己提权。admin/security_admin 为保留角色，不通过公开 API 新建、分配或解除。保留管理员初始化的 "*" 授权，不通过 API 新授予或删除 bootstrap admin 的该授权。角色与权限变更使用原有 AuditLog，在同一数据库事务中提交。重复授权和重复分配在顺序调用下幂等，并发冲突返回 409。

现有身份创建仍为 Day 4 内部 Service，不在本日新增公开注册接口。若开发库已有普通用户，可使用下面的 Swagger 流程。若只有 bootstrap admin，可先用管理员验证全部能力；普通用户可由可信开发脚本通过现有 identity_service.create_user 创建，严禁直接写明文密码。自动化专项测试自带隔离用户与数据，无需手工创建。

## Swagger 验证示例（已有开发数据库、Day 3 迁移和管理员）

1. 用管理员登录，取得 Token；Swagger Authorize 填入 access_token。GET /api/v1/auth/me 可查看当前 permissions，应包含 "*"。
2. POST /api/v1/access-control/roles，JSON：{"role_code":"reader","role_name":"只读用户"}，记录返回 id。
3. POST /api/v1/access-control/role-permissions，JSON：{"role_id":<上一步 id>,"permission_code":"agent.read"}。
4. GET /api/v1/access-control/users 获取同租户普通用户 ID。
5. POST /api/v1/access-control/users/{user_id}/roles/{role_id}，为该用户分配角色。
6. 用普通用户登录（替换 Swagger 中 Token）。GET /api/v1/agents 允许，且仅返回自己的 Agent；POST /api/v1/agents 因缺少 agent.create 被拒绝。普通用户调用管理接口也返回 403。
7. 管理员 GET /api/v1/access-control/role-permissions 找到该权限记录 id，DELETE /api/v1/access-control/role-permissions/{permission_id}。普通用户使用原 JWT 请求 Agent 列表应返回 403。

会话创建需要 conversation.create + agent.read；没有默认 Agent 时还需 agent.create。消息和流式对话需 conversation.write + agent.execute。会话中的隐式记忆搜索、提取分别检查 memory.read、memory.write，并遵循 enable_memory 开关。

审批列表保留原有普通用户看本人、管理角色看同租户的范围；批准/拒绝额外要求 approval.decide 和 admin/security_admin 管理角色。原有 tool risk policy 仍独立应用；本次未实现四眼原则，管理角色可能批准自己发起的审批。

## 后台执行

- 创建任务需要 task.create + agent.execute。自动化创建/启用额外需要 automation.write；停用/删除仅需 automation.write。
- Celery Worker 开始执行前重新从数据库加载身份和权限。自动化任务额外检查 automation.write。指定 Agent 必须属于任务用户、同租户且启用，不能自动退回至默认 Agent 绕过资源限制。
- 失权或资源不合法时将任务置为 failed，记录 authorization_denied 事件与审计，不调用模型、不抛出可自动重试的权限异常。
- 定时扫描重新检查权限；若不足则不创建任务，记录 audit 并推进 next_run_at（不更新 last_run_at，不自动关闭规则），授权恢复后的未来周期可正常执行。
- 已运行的任务/流式请求不做持续权限检查；完整撤权中止、并发幂等和任务恢复属于之后的任务阶段。

## 其他边界

- 现有 ACL 接口仍允许资源所有者配置同租户 ACL 元数据，但本次没有开启跨用户共享，grant 接口明确返回 sharing_active=false。写入 ACL 不改变现有私有资源边界。
- 健康检查、就绪检查、metrics、登录仍沿用原开放方式；/auth/me 只要求已认证。生产应在网络层保护 metrics 等运维端点。
- MCP 工具的远端副作用判断、网络出口安全、审批策略等仍待后续专门加固。RBAC 是应用的能力入口控制，并非对外部工具本身的安全认证。
- 不覆盖 .env、.venv、.git 或本地数据文件，不新增 DB 表。
- 参考 OWASP Authorization Cheat Sheet：https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html

## 本机验收（PowerShell）

解压补充包至项目根目录。已有 Day 4 测试依赖即可，无需升级依赖。

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise\backend"
& ".\.venv\Scripts\python.exe" -m pytest tests/test_rbac.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

专项 19 passed；全量 105 passed；静态检查 PASS；49 个业务 API 操作经过实际 HTTP 请求的默认拒绝验证。采用 SQLite 临时内存库、实际 FastAPI 路由和真实 JWT；模型调用、Celery 消息投递使用测试替身，不代表已完成 PostgreSQL、真实 Redis/Celery、LLM 或 Docker 环境的端到端验证。未推送 GitHub，由用户测试后提交。

可选启动后端（已有 PostgreSQL 和 Redis、正确配置，并完成原管理员初始化）：

```powershell
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Swagger: http://127.0.0.1:8000/docs

## Git 提交

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise"
git status --short
git add backend/app/core/dependencies.py backend/app/security/rbac.py backend/app/api/routes backend/app/agents/team.py backend/app/tasks/jobs.py backend/tests/test_rbac.py docs/DAY06.md
git diff --cached --stat
git commit -m "day06: enforce tenant-scoped RBAC across API and workers"
git push origin main
```

确认暂存仅包含预期文件，不提交密钥、虚拟环境和数据。

## Day 07 预告

P0 集成验收：从初始化、登录、RBAC 到租户隔离，补充管理员初始化与 API 验收说明，为 Day 8 Agent 运行时做好准备。
