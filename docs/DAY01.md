# Day 01：项目基线与健康检查

## 今日目标
建立可验证的项目基线，确保健康检查在依赖异常时能正确报告状态，并释放 Redis 连接。

## 今日改动
- 补齐 `P2-P7-完整功能实现手册.md`，使 README 引用和静态检查要求的路径一致。
- 整理 `/health` 与 `/ready` 实现。
- Redis `ping` 成功或失败后都会尝试关闭客户端连接。
- 新增健康检查单元测试，覆盖依赖正常、数据库异常、Redis 异常和 readiness 503。

## 本日范围
不新增登录、对话、模型调用、记忆或工具执行功能。这些功能留到后续日期逐步验收。

## 验收命令
在项目根目录执行：

```powershell
Set-Location .\backend
python -m pip install -e ".[dev]"
python scripts/validate_static.py
python -m pytest tests/test_health.py -q
```

如果依赖服务已经启动，还可以检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
```

预期：依赖正常时两个接口都返回 `healthy`；数据库或 Redis 不可用时 `/health` 返回 `degraded`，`/ready` 返回 HTTP 503。

## Git 提交建议

```powershell
git add backend/app/api/routes/health.py backend/tests/test_health.py docs/DAY01.md docs/P2-P7-完整功能实现手册.md
git commit -m "day01: establish project baseline and health checks"
```

不要提交 `.env`。提交前执行 `git status --short` 检查暂存文件。
