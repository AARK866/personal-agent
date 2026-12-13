from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import current_user, UserContext
from app.schemas.auth import LoginRequest, TokenResponse
from app.services.auth_service import login

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/login", response_model=TokenResponse)
async def login_api(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    return await login(db, payload.tenant_code, payload.username, payload.password)

@router.get("/me")
async def me(ctx: UserContext = Depends(current_user)):
    return {"id": ctx.user_id, "tenant_id": ctx.tenant_id,
            "tenant_code": ctx.tenant_code, "roles": ctx.roles}
