# Day 04：租户与用户基础数据层

## 今日目标

在 Day 3 已有 Tenant/User/Role/UserRole ORM 和 Alembic 迁移链上，增加可复用的身份数据访问层及内部业务服务，不提前开放注册或用户管理 API。

## 新增与修改

| 文件 | 变更 |
|---|---|
| backend/app/repositories/__init__.py | 新增数据访问层包 |
| backend/app/repositories/identity_repository.py | 租户查询、租户内用户查询/分页、添加实体 |
| backend/app/services/identity_service.py | 创建租户/用户、修改租户名称、用户查询/分页、启用/停用、参数及业务约束校验 |
| backend/app/services/auth_service.py | 登录复用 Repository，保持原有接口与错误语义 |
| backend/scripts/bootstrap_admin.py | 管理员初始化复用身份服务；重复运行不重新设置已有用户密码 |
| backend/tests/test_identity.py | 14 个异步 SQLite 隔离测试（含参数化测试） |
| backend/pyproject.toml | dev 可选依赖新增 aiosqlite，仅供测试使用 |
| docs/DAY04.md | 本日说明 |

## 分层与事务

- Repository 只负责 SQLAlchemy 数据查询及将新对象加入 Session，不提交事务。
- Service 负责业务规则、密码哈希、租户隔离、flush 获取主键或把待提交变更送到数据库。
- 调用方决定 commit/rollback。创建租户和用户可以在同一事务中原子完成。
- 租户内用户名唯一；不同租户可以使用同名用户。预检查用于提供清晰错误，最后由数据库唯一约束兜底；并发唯一键冲突可能抛出 IntegrityError，调用方必须回滚事务后处理。
- 所有按 ID/用户名的用户查询都要求 tenant_id；用户分页限定租户并稳定按 ID 排序。
- 新建用户不授予角色。用户停用不删除历史数据。
- 密码使用既有 bcrypt 哈希实现；8 字符起、最多 72 个 UTF-8 字节且不含 NUL，避免 bcrypt 长度截断。邮箱和昵称只做存储长度校验。
- 该 Service 为可信内部调用而设计，尚未对外开放管理路由；后续 API 必须从认证上下文确定 tenant_id、校验权限，并使用安全响应模型，不得直接序列化含 password_hash 的 ORM 实体。
- 不改变现有身份表结构，不新增 Alembic revision。生产仍使用 PostgreSQL + pgvector；测试用 SQLite 临时内存库，仅克隆相关表并将测试主键类型改为 INTEGER，不会修改生产 ORM 元数据。

## Windows 验收命令

解压本 ZIP 到原项目根目录（ZIP 内没有额外的项目根目录）。不会覆盖 .env、.venv 或 Git 文件。

在项目根目录执行：

```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pip install -e ".[dev]"
& ".\.venv\Scripts\python.exe" -m pytest tests/test_identity.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

本次交付环境：专项 14 passed，全量 45 passed，静态检查 PASS，已有 FastAPI 主应用导入成功。不需要启动 PostgreSQL、Redis 或模型服务进行这些测试。

如需验证真实数据库，确认 Day 3 已迁移成功（alembic current 为 0004_role_tenant_unique）、配置正确，且已设置强管理员密码后，才运行原有管理员初始化命令。请仅在开发数据库运行：

```powershell
& ".\.venv\Scripts\python.exe" -m alembic current
& ".\.venv\Scripts\python.exe" -m scripts.bootstrap_admin
```

不要重复运行数据库迁移或重建数据库来处理单元测试错误。本次未执行真实 PostgreSQL/Redis 或模型联调。

## Git 提交

在项目根目录执行：

```powershell
git status --short
git add backend/app/repositories backend/app/services/identity_service.py backend/app/services/auth_service.py backend/scripts/bootstrap_admin.py backend/tests/test_identity.py backend/pyproject.toml docs/DAY04.md
git commit -m "day04: add tenant-scoped identity repository and service"
git push origin main
```

不要提交 .env、真实密码、模型 API Key、.venv、数据库文件。

## 下一天

Day 05：密码与 JWT 认证行为补强，包括登录错误边界、Token 验证、认证测试。
