# Day 15：P2 长期记忆引擎 · 智能抽取与去重管理

## 今日目标

在 Day 13 的记忆模型和 Day 14 的向量检索基础上，实现更可靠的自动记忆写入、精确重复合并和只读相似候选预览。

本次不增加依赖、迁移或前端页面。可直接覆盖 Day 14 项目。

## 1. 自动记忆抽取

- 普通聊天及 SSE 完成并保存正式回复后，抽取器只接收本轮用户输入，不再把模型自己的回答当作用户事实。仍需本轮 enable_memory=true 且当前用户具有 memory.write 权限。
- 新增独立 MemoryExtractor，独立的 8 秒默认超时、关闭 SDK 自动重试。无 LLM Key、全局关闭、空输入、超长输入、疑似常见凭据时跳过抽取；失败只记录简短警告，不记录原始异常或输入。
- 严格接收 JSON 数组或完整的 JSON Markdown 围栏；最多处理前五条候选，输出上限 65536 字符，用户输入上限 20000 字符。无效字段、未知类型、非数值分数、越界或低分候选、过短文本和常见凭据格式不写入。中文四字符事实也可提取。
- 使用规则提示词要求抽取用户明确表达的事实，不保存一次性闲聊、假设、敏感信息、未经证实的推断和指令。模型抽取与凭据检测都是启发式处理，不保证识别所有隐私、提示注入或模型幻觉。
- 一批内的完全相同候选先合并，保留首条正文、各自较高的重要性和置信度；各候选独立提交，后续失败保留已提交的记录，并停止本轮剩余写入。外部取消仍向上传递。

## 2. 重复识别与安全合并

| 情况 | 自动写入策略 |
| --- | --- |
| 同租户、同用户、同类型、规范化文本完全相同 | 沿用已有记录 |
| 重复自动记忆 | 仅更新重要性、置信度的较高值及最多 20 个去重的来源会话 ID |
| 与手动记忆相同 | 不改手动正文、分数、来源或元数据 |
| 只是语义相似 | 不自动合并或删除 |
| 否定、数字、标点不同 | 不视为相同文本 |
| 不同租户、用户或类型 | 独立存储 |
| 已软删除 | 不参与当前活跃记忆去重 |

规范化采用 Unicode NFC、首尾与连续空白折叠、casefold；保留原正文、标点、数字。大小写和空白的区别因此不会触发新记录。重复内容没有修改，故不生成 Day 13 内容版本。来源列表保存在原有 metadata JSON 字段的 observed_conversation_ids 中，原始 source_id 保留；不是每条消息的计数或完整审计日志。

在已有活跃同类型记忆上按主键分批扫描（每页 100 条，仅取 ID 和正文），不依赖 Embedding Key，不因默认列表或 Top-K 检索遗漏精确重复。找到重复后通常不再调用 Embedding。新候选先完成外部向量请求，再锁定活跃用户数据行并重新检查重复；PostgreSQL 默认 READ COMMITTED 隔离级别下，同一用户的自动写入走相同的 FOR NO KEY UPDATE 锁。当锁定记忆后发现人工编辑/删除，放弃该次合并，避免改错记录。

手动创建仍保留原始显式创建语义，可以创建重复记录；未建立数据库唯一约束，历史重复数据不会自动清理，人工创建/修改与自动抽取并发不保证全局唯一。后续可以设计索引化指纹；当前扫描时间随单用户活跃记忆量增长。

## 3. 新增只读候选预览接口

```http
POST /api/v1/memories/duplicates
Authorization: Bearer <access token>
Content-Type: application/json
```

请求例：

```json
{"memory_type": "preference", "content": "喜欢绿茶", "top_k": 5}
```

结果示例（示意数据，不代表真实模型分数）：

```json
[
  {"id": 12, "content": "喜欢绿茶", "match_type": "exact", "similarity": 1.0},
  {"id": 19, "content": "平时爱喝绿茶", "match_type": "similar", "similarity": 0.95}
]
```

权限：memory.read；只返回当前身份的活跃同类型记忆；top_k 1–30。先返回精确匹配，再取符合阈值的向量候选（余弦相似度 = 1 - cosine_distance），不是 RRF 得分。无有效向量或向量 SQL 能安全降级时仅返回精确匹配，利用原有 SAVEPOINT 保持会话可用。接口不合并、不改分数、不删除；相似度只用于人工查看，不意味着事实等价。向量预览会将输入发送至已配置的外部 Embedding 服务。

## 4. 可选配置

不修改旧 .env 即使用内置默认值：

```env
MEMORY_EXTRACTION_ENABLED=true
MEMORY_EXTRACTION_TIMEOUT_SECONDS=8
MEMORY_EXTRACTION_MIN_IMPORTANCE=0.4
MEMORY_EXTRACTION_MIN_CONFIDENCE=0.7
MEMORY_DUPLICATE_SIMILARITY_THRESHOLD=0.9
```

MEMORY_EXTRACTION_ENABLED=false 关闭自动抽取，不影响手动记忆 CRUD 或检索。单次模型请求受上述独立超时约束，聊天整个可选 Memory 处理仍受 Day 12 的 CHAT_MEMORY_TIMEOUT_SECONDS 总预算（默认 15 秒）约束。多条候选可能仅有部分在预算内保存。启用向外部 LLM/Embedding 请求需使用授权的非敏感测试数据，可能产生费用；不要提交真实 API Key。

## 5. 本机测试命令

从原项目根目录执行：

```powershell
Set-Location .\backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_day15_memory.py tests/test_p0_acceptance.py -k day15 -q
& ".\.venv\Scripts\python.exe" -m pytest tests -q
& ".\.venv\Scripts\python.exe" scripts/validate_static.py
```

当前工作环境实际通过全部 345 项后端测试和 4 项子测试（Day 15 新增 52 项），8 项前端既有 SSE 测试通过，静态检查和迁移链检查通过。

覆盖非法输出、低置信度/低重要性、凭据启发式、模型超时/异常与取消、用户输入边界、跨租户及同租户隔离、手动记忆保护、来源去重、分页精确匹配、只读候选接口、部分提交及向量查询失败降级。集成测试使用独立内存 SQLite 和替身模型；PostgreSQL 锁与 SQL 的方言编译不等于真实并发或 pgvector 执行验证。

## 6. 本日边界

不自动合并语义近似事实，不自动物理删除旧重复记录；后续用户再次表达已软删除的事实可能生成新记忆。没有完整敏感数据防泄漏系统、向量模型版本治理和前端候选管理页面。下一日继续 P2 记忆生命周期与前端/接口整合验收。

## 7. Git（原项目根目录）

```powershell
git status --short
git add .env.example backend/app/api/routes/conversations.py backend/app/api/routes/memories.py backend/app/core/config.py backend/app/memory/deduplication.py backend/app/memory/extraction.py backend/app/memory/repository.py backend/app/memory/service.py backend/app/schemas/memory.py backend/tests/test_day15_memory.py backend/tests/test_p0_acceptance.py docs/DAY15.md
git diff --cached --stat
git commit -m "day15: add validated memory extraction and safe deduplication"
git push origin main
```
