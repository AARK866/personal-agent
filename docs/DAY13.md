# Day 13：P2 长期记忆引擎 · 数据模型与版本历史

## 今日目标

统一手动保存和模型抽取的记忆类型及字段约束，沿用已有的 `memories`、`memory_versions` 数据表，为后续向量检索和记忆治理打好基础。

**不新增迁移、不增加依赖、不修改前端。** 已应用 Day 12 的项目可直接覆盖本次补充包；已有数据不会自动重写。

## 记忆类型

| 类型 | 含义 |
| --- | --- |
| profile | 用户画像，如职业、稳定背景 |
| preference | 用户长期偏好 |
| semantic | 可长期复用的事实与知识 |
| episodic | 已发生的经历与事件 |
| task | 长期目标或任务 |
| relationship | 有意义的关系上下文 |

创建及编辑会删除首尾空白，内容 2–10000 字符；重要性、抽取置信度均为有限的 0–1 数值；修改原因最多 256 字符。非法类型、空白内容、越界分数会被拒绝。历史数据不会补写或清洗。抽取模型返回非数组时不写入；前五条候选中的非法数据直接跳过，不再将未知类型悄悄转换成 semantic。内容过短或已有完全相同的候选仍跳过。

## 数据行为

- 通过 MemoryRepository 统一按 tenant_id、user_id、active 状态限定查询。历史表通过 JOIN 记忆主表限定权限，防止仅凭 memory_id 跨边界读取。
- PostgreSQL 下更新、遗忘使用主记录行锁；修改内容和版本写入同一事务。首次创建不是一次修改；第一次实际编辑产生 version=1。同样的规范化内容不产生新版本，历史按版本降序显示。
- 删除是软删除，清空当前向量、排除列表及检索结果、禁止编辑和历史读取；拥有者重复删除仍成功。旧内容及版本仍在数据库，不等于物理擦除。
- 普通关键词搜索将 %、_ 等作为字面字符，保留现有的向量混合检索机制。重要性与时间相同时，使用 id 保证列表和关键词排序稳定。

## API

所有接口沿用 /api/v1 前缀、JWT 和 memory.read / memory.write 权限。

| 方法 | 地址 | 说明 |
| --- | --- | --- |
| GET | /memories?memory_type=preference&limit=20 | 可选分类过滤，limit 1–100，默认 100 |
| POST | /memories | 创建记忆（原响应字段不变） |
| POST | /memories/search | query 去除首尾空白；memory_types 限定六种类型；top_k 1–30 |
| PUT | /memories/{id} | 内容变化时新增一条版本 |
| GET | /memories/{id}/versions?limit=50&offset=0 | 新版历史接口，limit 1–100，offset 非负 |
| DELETE | /memories/{id} | 软删除 |

版本接口示例（第二次编辑后）：

```json
[
  {"version": 2, "old_content": "喜欢蓝色", "new_content": "喜欢绿色", "change_reason": "更新偏好"},
  {"version": 1, "old_content": "喜欢红色", "new_content": "喜欢蓝色", "change_reason": null}
]
```

未修改的合法记忆返回空数组；不存在、无权访问或已删除的记忆返回 404。无 JWT 返回 401，缺少读取权限返回 403，请求字段错误返回 422。

启动本地 API 后可以在 Swagger（http://127.0.0.1:8000/docs）使用已有测试账户验证上述接口，不需要真实 LLM 或 Embedding Key。注意选择测试数据。

## 自动化验收

从原项目根目录执行：

```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_memory.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests/test_p0_acceptance.py -k day13 -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

如本机依赖缺失，先使用同一个虚拟环境安装开发依赖：

```powershell
& ".\.venv\Scripts\python.exe" -m pip install -e ".[dev]"
```

当前工作环境实际通过全部 255 项后端测试及 4 项子测试（其中记忆模型测试 21 项、Day 13 HTTP/ORM 集成测试 2 项）；前端既有 SSE 测试 8 项通过，静态检查和迁移链检查通过。

新增集成测试使用独立的内存 SQLite 数据库、真实 HTTP 路由、JWT/RBAC 及 ORM，关闭外部 Embedding 并使用抽取模型替身，不访问真实 API。验证不同租户、同租户不同用户、非法类型、关键词通配符、版本分页、无变化编辑和软删除。这不是 PostgreSQL 并发锁、pgvector 距离计算或真实供应商的联调测试。

## 阶段边界

今天只实现 P2 的数据契约与基础生命周期。未增加数据库级版本唯一约束、历史物理清除、旧数据规范化、恢复历史版本按钮或前端版本列表。行锁方案针对 PostgreSQL 默认 READ COMMITTED 和经此服务更新的写入路径；SQLite 不验证行锁。下一天继续 Embedding 适配、异常降级与检索。

## Git（从原项目根目录）

```powershell
git status --short
git add backend/app/api/routes/memories.py backend/app/memory/repository.py backend/app/memory/schemas.py backend/app/memory/service.py backend/app/schemas/memory.py backend/tests/test_memory.py backend/tests/test_p0_acceptance.py docs/DAY13.md
git diff --cached --stat
git commit -m "day13: add scoped memory lifecycle and version history"
git push origin main
```
