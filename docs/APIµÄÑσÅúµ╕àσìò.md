# API 接口清单（P0-P7）

所有业务接口均位于 `/api/v1`，除登录外需携带 `Authorization: Bearer <token>`。

## P0
- POST `/auth/login`
- GET `/auth/me`

## P1
- GET/POST `/conversations`
- GET `/conversations/{id}/messages`
- POST `/conversations/{id}/messages`
- POST `/conversations/{id}/stream`
- GET/POST `/agents`

## P2
- GET/POST `/memories`
- POST `/memories/search`
- PUT/DELETE `/memories/{id}`

## P3
- GET `/skills`
- POST `/skills/{name}/execute`
- POST/GET `/mcp/servers`
- GET `/mcp/servers/{id}/tools`
- POST `/mcp/servers/{id}/tools/call`

## P4
- POST `/agents/{id}/team`
- POST `/agents/{id}/run`
- GET `/agents/runs`

## P5
- GET/POST `/tasks`
- GET `/tasks/{id}`
- GET/POST `/automations`
- PATCH/DELETE `/automations/{id}`

## P6
- POST/GET `/tool-executions`
- GET `/approvals`
- POST `/approvals/{id}/approve`
- POST `/approvals/{id}/reject`
- GET `/audit-logs`（admin/security_admin）

## P7
- GET `/health`
- GET `/ready`
- GET `/api/v1/metrics`

## P6 扩展
- GET/POST `/access-control/role-permissions`
- GET/POST `/access-control/acl`
- DELETE `/access-control/acl/{id}`
