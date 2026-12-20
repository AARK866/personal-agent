from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.dependencies import current_user, UserContext
from app.schemas.auth import LoginRequest, TokenResponse
from app.services.auth_service import login

class AuthRoute(APIRoute):
    """Keep malformed login credentials out of validation response bodies."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                errors = [
                    {key: item[key] for key in ("type", "loc", "msg") if key in item}
                    for item in exc.errors()
                ]
                raise HTTPException(status_code=422, detail=errors) from None

        return handle


router = APIRouter(prefix="/auth", tags=["auth"], route_class=AuthRoute)

@router.post("/login", response_model=TokenResponse)
async def login_api(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    return await login(db, payload.tenant_code, payload.username, payload.password)

@router.get("/me")
async def me(ctx: UserContext = Depends(current_user)):
    return {"id": ctx.user_id, "tenant_id": ctx.tenant_id,
            "tenant_code": ctx.tenant_code, "roles": ctx.roles,
            "permissions": sorted(set(ctx.permissions))}
