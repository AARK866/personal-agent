# Day 16 · 长期记忆管理与 P2 验收

覆盖 Day 15 根目录，重新构建或重启前端。后端沿用原接口，无需迁移或新增依赖。

## 页面验收

1. 登录后打开 /memory，新增一条任务「每周整理笔记」。按类型筛选并检索「整理」。普通列表最多 100 条，搜索最多 30 条。
2. 打开「编辑与查重」，可以修改内容并填写原因。点击「检查同类重复记忆」才会调用查重接口。编辑时排除当前记录，最多展示五条候选。内容或类型变化会清空旧结果。选择「仍然保存」会保留独立记录，系统不会自动合并相似内容。
3. 保存后查看「版本历史」，每次加载十条修改记录，按新到旧排列。可对照前后正文和修改原因。首次创建没有修改记录。
4. 仅用测试记录验证遗忘。先取消，确认记录仍在，再确认遗忘。此操作是软删除，用户无法通过页面查看已遗忘的历史。
5. 如果未配置 Embedding，查重仅返回规范化文字相同的记录。启用外部服务后，查重可能发送正文并产生费用。相似度用于人工核对。

## PowerShell 验证

沿用已安装项目依赖的开发环境。前端测试沿用 Node 24 直接加载 TypeScript 的方式。

```powershell
Set-Location backend
& ".\.venv\Scripts\python.exe" -m pytest tests/test_p0_acceptance.py -k day16 -q
Set-Location ..\frontend
node --test tests/memory-tools.test.mjs tests/chat-stream.test.mjs
npm run build
Set-Location ..
git add backend/tests/test_p0_acceptance.py frontend/src/api/memory-tools.ts frontend/src/views/Memory.vue frontend/tests/memory-tools.test.mjs docs/DAY16.md
git diff --cached --stat
git commit -m "day16: integrate memory management, history and duplicate preview"
git push origin main
```

集成用例通过本地 SQLite、JWT 和真实 HTTP 路由验证新增、查重、连续修改十二次、历史翻页、分类搜索、遗忘与历史访问边界。未覆盖真实 PostgreSQL 向量召回、在线模型质量和生产部署。
