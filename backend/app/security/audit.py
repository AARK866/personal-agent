from app.models.advanced import AuditLog

async def write_audit(db, tenant_id: int, actor_user_id: int | None, action: str,
                      resource_type: str, resource_id: str | None = None,
                      outcome: str = "success", details: dict | None = None, ip_address: str | None = None):
    db.add(AuditLog(tenant_id=tenant_id, actor_user_id=actor_user_id, action=action,
        resource_type=resource_type, resource_id=resource_id, outcome=outcome,
        details=details or {}, ip_address=ip_address))
