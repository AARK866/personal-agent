from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    tenant_code: str = Field(default="demo", min_length=2, max_length=64)
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128, repr=False)


class UserProfile(BaseModel):
    id: int
    tenant_id: int
    tenant_code: str
    username: str
    nickname: str | None = None
    roles: list[str]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfile
