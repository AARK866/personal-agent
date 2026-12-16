# Day 03：身份模型约束与 Alembic 迁移链治理

## 今日目标

让 ORM 模型和数据库迁移对租户内角色编码的唯一性保持一致，并让静态检查能够发现迁移链断裂、重复 revision、循环依赖和多个 head。

## 今日改动

- `backend/app/models/identity.py`
  - `Tenant.tenant_code` 保留唯一约束，不再额外声明冗余索引。
  - `Role` 的唯一约束明确为 `(tenant_id, role_code)`，与企业多租户下角色编码的唯一范围一致。
  - 移除 `Role.tenant_id` 的单列索引声明；复合唯一索引以 `tenant_id` 为首列，能够支持按租户过滤角色。
- `backend/migrations/versions/0004_role_tenant_unique.py`
  - 新增 Alembic 迁移，为 `roles` 表增加 `uq_roles_tenant_code`。
  - 添加约束前先检查历史数据是否存在同一租户下重复的 `role_code`。
  - 如果存在重复数据，迁移会明确报错并停止，不会自动删除或合并用户数据。
- `backend/scripts/validate_static.py`
  - 增强迁移链检查：唯一根节点、唯一 head、父 revision 存在、revision ID 不重复、无循环、所有节点可从根节点到达。
- `backend/tests/test_migration_chain.py`
  - 新增 5 个迁移链验证用例。

## 迁移前检查

在 PostgreSQL 中先检查是否存在重复角色编码：

```sql
SELECT tenant_id, role_code, COUNT(*) AS duplicate_count
FROM roles
GROUP BY tenant_id, role_code
HAVING COUNT(*) > 1;
```

如果返回记录，需要先人工确认并处理重复角色；不要直接删除数据。建议先备份数据库。

## 验收命令

在项目根目录：

```powershell
Set-Location .\backend
python -m pytest tests/test_migration_chain.py -q
python scripts/validate_static.py
```

在确认 `.env` 中的 PostgreSQL 连接地址正确、数据库已备份且重复数据检查通过后，再执行真实迁移：

```powershell
alembic upgrade head
alembic current
alembic history
```

预期当前版本为 `0004_role_tenant_unique`。如果数据库尚未初始化，应先按项目现有流程创建数据库，再执行迁移。

## 本日范围

- 不创建用户注册/登录接口。
- 不自动创建业务数据。
- 不使用 `Base.metadata.create_all()` 替代 Alembic。
- 不自动清理重复角色数据。
- 不代表已经在用户本机 PostgreSQL 上执行真实迁移；真实迁移结果以本机命令输出为准。

## Git 提交建议

```powershell
Set-Location ..
git status --short
git add backend/app/models/identity.py backend/migrations/versions/0004_role_tenant_unique.py backend/scripts/validate_static.py backend/tests/test_migration_chain.py docs/DAY03.md
git commit -m "day03: align role constraints and validate migrations"
git push origin main
```
