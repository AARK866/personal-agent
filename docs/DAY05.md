# Day 05：密码与 JWT 认证补强

## 基线与范围

基于 Day 1～4 原有项目，不重新生成源码。本次保持 PostgreSQL/pgvector、现有表结构、现有 bcrypt 哈希和登录 API，不新增依赖和 Alembic revision。

## 变更文件

| 文件 | 说明 |
|---|---|
| backend/app/core/security.py | 统一密码规则；异常哈希拒绝认证；JWT 签名、必要声明、过期与身份类型校验；401 Bearer 响应 |
| backend/app/core/config.py | JWT 算法仅允许现有对称密钥方案 HS256/HS384/HS512 |
| backend/app/core/dependencies.py | 当前请求重新从数据库核验租户、用户、角色及权限 |
| backend/app/services/identity_service.py | 复用统一的密码输入校验 |
| backend/app/services/auth_service.py | 异步线程执行 bcrypt；不存在或停用账户与错误密码统一返回 401 |
| backend/app/schemas/auth.py | 明确 UserProfile 响应结构，排除 password_hash |
| backend/app/api/routes/auth.py | 认证路由的 422 参数错误不返回请求密码原值 |
| backend/tests/test_security.py | 密码和 JWT 单元测试 |
| backend/tests/test_identity.py | HTTP 认证接口与身份状态集成测试 |
| docs/DAY05.md | 本说明 |

## 登录与认证链路

1. POST /api/v1/auth/login：读取 tenant_code、username、password。
2. Identity Repository 查询有效租户和租户内用户。
3. 后台线程执行 bcrypt 校验，避免在请求协程中直接执行耗时哈希。不存在或停用的账号不会签发 Token；在有效密码格式下执行 dummy_verify，降低显著的时序差异（并非完全恒定时间）。
4. 签发包含 sub、tenant_id、tenant_code、roles、iat、exp 和 type=access 的 JWT。
5. 客户端后续请求携带 Authorization: Bearer <token>。
6. current_user 验证签名与必要声明、Token 类型、有效期和身份 ID。
7. 重新查询租户和用户状态、校验归属与租户编码，再按数据库中当前角色和权限构造可信 UserContext。JWT 中 roles 仅为快照，不能独立授权。

## 重要边界

- bcrypt 最大输入长度按 UTF-8 字节计算，不是字符数；使用此前 Day 4 的最少 8 字符、最多 72 字节且无 NUL 的约束，同时应用于创建和验证。旧的超长密码不再允许靠截断验证，若存在历史此类账号，应通过可信的密码重置流程处理。
- 默认 JWT 算法依旧 HS256，允许 HS384/HS512；不允许 none 或非本项目支持的算法。若本地 .env 配置其他算法，需要调整后重新登录。现有正常签发的 JWT 声明结构不变。本次要求 exp/iat/sub 等必要字段，过期时刻即拒绝；服务器应保持时钟同步。没有设置额外时钟容差。
- 无效凭据、过期/签名错误、账号/租户停用等返回 401 和 WWW-Authenticate: Bearer。已有权限校验仍返回 403。认证参数格式错误为 422，错误中的 input/ctx 不返回，仅保留 type/loc/msg。
- 角色与权限按请求时的数据库状态判定；停用后旧 Token 不可用，但重新启用后仍未过期的旧 Token 可能恢复有效。本次不实现 refresh token、Token 黑名单、全局注销、密钥轮换、登录限流/MFA。生产环境需继续补齐。
- 保留已有 bcrypt 以兼容现有数据，不声称其为新系统最佳选项；未来可评估 Argon2id 与渐进迁移。
- 参考：OWASP Password Storage Cheat Sheet (https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)，Authentication Cheat Sheet (https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)，RFC 7519 (https://www.rfc-editor.org/rfc/rfc7519.html)。

## Windows 验收

解压本次 ZIP 到项目根目录，允许覆盖对应文件，不覆盖 .env/.venv/.git，不需要安装新依赖（已安装 Day 4 dev 依赖）。

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise\backend"
& ".\.venv\Scripts\python.exe" -m pytest tests/test_security.py tests/test_identity.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

预期专项 57 passed、全量 86 passed、静态检查 PASS；Day 5 在交付环境执行了全量测试，包含 SQLite 内存数据库和真实 FastAPI 认证路由请求（不需要模型 Key、Redis 或 PostgreSQL 运行）。真实 PostgreSQL/Docker 联调与生产压测未执行。

可选手动联调（已有 PostgreSQL、Redis、正确 .env 并完成 Day 3 迁移及开发账号初始化）：启动后端并在 Swagger 调用 POST /api/v1/auth/login，将返回的 access_token 用于 GET /api/v1/auth/me；错误密码预期 401。不要在终端记录或截图中分享真实 Token/密码。不要使用生产库进行停用账号测试。

```powershell
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Swagger: http://127.0.0.1:8000/docs

## GitHub 提交

```powershell
Set-Location "C:\Users\20983\Desktop\8\personal-agent-enterprise"
git status --short
git add backend/app/core/security.py backend/app/core/config.py backend/app/core/dependencies.py backend/app/services/identity_service.py backend/app/services/auth_service.py backend/app/schemas/auth.py backend/app/api/routes/auth.py backend/tests/test_security.py backend/tests/test_identity.py docs/DAY05.md
git commit -m "day05: harden password and JWT authentication"
git push origin main
```

先确认测试通过，再提交。不提交 .env、真实凭据、数据库数据和虚拟环境。

## 下一天

Day 06：RBAC 角色权限与资源访问隔离，补充权限依赖及 403/越权测试。
