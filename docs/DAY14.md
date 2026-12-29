# Day 14：P2 长期记忆引擎 · Embedding 与混合检索

## 今日目标

沿用 Day 13 的记忆模型、版本控制和租户隔离，完善已有的向量列和模糊检索。今天没有数据库迁移、没有新依赖、没有前端改动；API 的成功响应格式不变。

## 1. Embedding 适配层

- 新增 `app/memory/embedding.py`：按需初始化 OpenAI 兼容的 Embedding 客户端、复用客户端、独立的请求超时、关闭 SDK 自动重试、向量校验与降级。
- ORM 和适配器共用 1536 维存储常量，匹配已有迁移 `0003_p2_p7_enterprise` 的 `vector(1536)`。
- 拒绝错误维度、非实数、NaN/Infinity、全零向量。将合法向量稳健地 L2 归一化后再存储，避免极端坐标导致 float32 溢出；余弦方向保持不变。
- 无 Key、配置维度不匹配、供应商初始化/调用异常、超时或无效响应时，返回 None，不记入外部供应商的原始错误和输入文本。创建或编辑仍写入原文；编辑失败会清除旧向量，防止旧向量指向新内容。外部取消继续向上抛出。
- 客户端关闭本地 tokenizer 自动分块，把文本交给兼容端点处理；如果超过供应商输入限制，自动降级。没有静默截断文本。

## 2. 混合检索

| 步骤 | 行为 |
| --- | --- |
| 1. 查询边界 | 同一个 tenant_id、user_id、active 状态、可选记忆分类 |
| 2. 关键词 | 字面大小写不敏感的子串搜索；沿用重要性、创建时间、ID 排序 |
| 3. 向量 | pgvector 余弦距离升序，跳过空向量和非有限距离；保留可利用现有 HNSW 索引的 SQL 形式 |
| 4. 融合 | 每路最多取 3 × top_k 个候选，按 ID 去重并融合 |
| 5. 输出 | 取 top_k 条记忆，保持旧 API 响应格式 |

使用已有的加权 RRF 公式：

```text
score = 0.45 / (60 + lexical_rank) + 0.55 / (60 + vector_rank)
```

不在某一路出现的记忆不贡献该路分数。同一候选只计一次，两个列表中都出现的记录累加两路分数；分数完全相同按 ID 升序打破平局。向量路径不可用时直接返回关键词结果。RRF 分数不是余弦相似度或相关性概率。

向量 SQL 单独使用事务 SAVEPOINT。如果语句失败而连接/外层事务仍可用，回滚 SAVEPOINT 并返回已获取的关键词结果；数据库连接彻底失效或外层事务已失败时仍向上报告错误，不能假装数据库健康。

## 3. 配置

在已有的本机 `.env` 中按需设置：

```env
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSIONS=1536
EMBEDDING_TIMEOUT_SECONDS=8
EMBEDDING_API_KEY=
EMBEDDING_BASE_URL=https://api.openai.com/v1
```

默认超时 8 秒（每次异步向量请求，正数且最多 120 秒），不改旧 `.env` 也可使用默认值。它不是整个 SQL/聊天请求的超时；SDK 同步构造和内部阻塞不保证能被协作式取消。独立的聊天 Memory 总预算仍由 Day 12 的 CHAT_MEMORY_TIMEOUT_SECONDS 控制。

留空 Key 即可仅使用关键词检索。需要语义检索时可填写自己有权使用的 OpenAI 兼容 Embedding 端点、模型和 Key；维度必须为 1536。请勿将真实 Key 写入 `.env.example` 或提交到 GitHub。

启用后会把记忆内容与检索文本提交给相应的外部供应商，可能产生费用；仅在确认数据处理与费用可接受时配置。LLM Key 与 Embedding Key 独立。

## 4. 自动化验收

在原项目根目录执行：

```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_day14_embedding.py -q
& ".\.venv\Scripts\python.exe" -m pytest tests/test_p0_acceptance.py -k day14 -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

当前工作环境实际通过全部 293 项后端测试及 4 项子测试（Day 14 专项 38 项），前端既有 SSE 测试 8 项通过，静态检查及迁移链检查通过。

专项覆盖向量归一化、非法向量、无 Key/错误维度、不敏感日志、超时与取消、真实 SDK 的本地 HTTP 模拟请求、PostgreSQL 方言 SQL 生成、混合排序和向量独占候选。集成用内存 SQLite、真实 HTTP/JWT/ORM、假 Embedding 供应商模拟存储与更新；通过 SQLite 不支持 pgvector 运算符的真实 SQL 错误验证 SAVEPOINT 回滚后仍能继续查询与修改。

在本机使用实际 PostgreSQL/pgvector 和已授权的 Embedding 服务时，可以通过 Swagger 创建两条测试记忆（如“偏爱深焙咖啡”和“习惯步行通勤”），然后调用 `POST /api/v1/memories/search`，查询“喜欢哪种咖啡”与“咖啡”。前者可用于观察语义检索、后者可验证关键词命中。样本和模型不保证特定排名。关闭 Embedding Key 并重启开发 API 后，再查询“咖啡”应仍返回匹配的测试记忆。仅使用非敏感测试数据；真实供应商请求可能收费，关闭 Key 后历史向量仍在数据库。测试完成可软删除这些记忆。

## 5. 阶段边界

- 不改变历史迁移或已保存向量，不自动回填缺失向量；旧数据依旧可关键词检索。变更 Embedding 模型即使维度相同也可能导致向量不可比较，目前没有按模型版本隔离旧向量的机制；保持同一模型直至完成后续重建流程，不能仅凭维度相同就混用。
- 尚未进行真实 PostgreSQL 索引执行计划、跨租户大量数据召回率、供应商在线联调。HNSW 是近似检索，过滤后可能返回少于预期的候选；没有全量扫描补偿或最小相关度阈值。单一失败降级只覆盖已说明的范围。
- 修改时的向量请求仍处在 Day 13 的记录锁内（受单次 Embedding 超时限制）。未新增后台向量回填队列；下一天继续记忆抽取与去重治理。

## 6. Git（原项目根目录）

```powershell
git status --short
git add .env.example backend/app/core/config.py backend/app/models/memory.py backend/app/memory/constants.py backend/app/memory/embedding.py backend/app/memory/repository.py backend/app/memory/retrieval.py backend/app/memory/service.py backend/tests/test_day14_embedding.py backend/tests/test_p0_acceptance.py docs/DAY14.md
git diff --cached --stat
git commit -m "day14: add validated embeddings and resilient hybrid retrieval"
git push origin main
```
