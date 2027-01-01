# Day 17 · 技能注册、发现和执行

将补丁解压到 Day 16 项目根目录并重启后端。沿用 skills 表和已有依赖。前端和 MCP 调用流程不变。

## 验收示例

用已有开发账号在 Swagger 登录，依次调用下列接口。所有路径均以 /api/v1 为前缀。

1. GET /skills 返回当前租户的可用技能和内置技能。GET /skills/text_statistics 可查看输入规则。两者需要 skill.read。
2. POST /skills/register 需要 skill.register。使用下列测试数据会写入一条租户技能。如果已经注册过，同名请求返回 409。

```json
{
  "skill_code": "short_text",
  "skill_name": "短文统计",
  "handler_key": "text_statistics",
  "input_schema": {"properties": {"text": {"maxLength": 5}}}
}
```

3. GET /skills/short_text 应显示 text 必填，最多五个字符。
4. POST /skills/short_text/execute 需要 skill.execute。传入以下请求可统计 3 个字符、2 个以空白分隔的词和 1 行。

```json
{"arguments":{"text":"A B"}}
```

5. 改成六个字符应返回 422。其他租户无法查看或执行此别名。审批策略要求确认时返回 409，尚未创建审批单。默认异步执行时限为 10 秒，超时返回 504。协作式超时无法中断阻塞的同步代码。

## 兼容性

- 当前允许注册服务端已登记的 current_datetime 和 text_statistics 的租户别名。不会执行上传代码。内置名称保留，禁用名称也占用该租户的编码。
- 限定为闭合对象和字符串参数，支持必填、长度、枚举、描述及与处理函数一致的默认值。现有处理函数的必填和长度限制继续生效。外部引用、正则和额外字段不受支持。已有不兼容定义会从列表隐藏，访问时返回 404，原始行保留。升级前可先核对已有自定义规则。
- 时间查询默认 UTC。无效或本机缺少时区数据的名称返回 422。文本统计最多 20000 个字符，词数按空白切分。
- PostgreSQL 下注册路径锁定租户行后检查同名记录。未增加数据库唯一约束，直接写库不受此约束。SQLite 集成测试不能验证 PostgreSQL 并发行为。

## PowerShell

从项目根目录执行专项测试，测试使用内存数据库。

```powershell
Set-Location backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_day17_skills.py tests/test_rbac.py -k day17 -q
Set-Location ..
git add backend/app/api/routes/skills.py backend/app/skills/builtin.py backend/app/skills/contracts.py backend/app/skills/executor.py backend/app/skills/registry.py backend/tests/test_day17_skills.py backend/tests/test_rbac.py docs/DAY17.md
git diff --cached --stat
git commit -m "day17: unify skill discovery, input validation and execution"
git push origin main
```
