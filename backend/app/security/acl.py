from sqlalchemy import select
from app.models.advanced import ResourceACL

LEVEL = {"read": 1, "write": 2, "admin": 3}

async def has_resource_access(db, tenant_id: int, owner_user_id: int, subject_user_id: int,
                              resource_type: str, resource_id: str, required: str = "read") -> bool:
    if subject_user_id == owner_user_id:
        return True
    required_level = LEVEL.get(required, 99)
    rows = await db.scalars(select(ResourceACL.permission).where(
        ResourceACL.tenant_id == tenant_id,
        ResourceACL.owner_user_id == owner_user_id,
        ResourceACL.subject_user_id == subject_user_id,
        ResourceACL.resource_type == resource_type,
        ResourceACL.resource_id == resource_id))
    return any(LEVEL.get(permission, 0) >= required_level for permission in rows)
