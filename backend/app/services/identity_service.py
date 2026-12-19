"""Internal identity operations. Do not expose these without authorization.

Services validate business rules and flush changes; the caller commits or
rolls back the full transaction. Database uniqueness constraints remain the
authority in the event of concurrent writes.
"""

from asyncio import to_thread

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.identity import Tenant, User
from app.repositories import identity_repository as repo


class IdentityError(Exception):
    """Base class for expected identity business errors."""


class IdentityValidationError(IdentityError):
    """Invalid identity input."""


class IdentityConflictError(IdentityError):
    """A tenant code or username already exists."""


class IdentityNotFoundError(IdentityError):
    """The requested tenant/user was not found in its allowed scope."""


def _identifier(value: str, label: str) -> str:
    if not 2 <= len(value) <= 64 or value.strip() != value or not value.strip():
        raise IdentityValidationError(
            f"{label} must be 2-64 characters with no surrounding whitespace"
        )
    return value


def _display_name(value: str) -> str:
    value = value.strip()
    if not 1 <= len(value) <= 128:
        raise IdentityValidationError("tenant name must be 1-128 characters")
    return value


async def create_tenant(
    db: AsyncSession, *, tenant_code: str, name: str
) -> Tenant:
    code = _identifier(tenant_code, "tenant_code")
    name = _display_name(name)
    if await repo.get_tenant_by_code(db, code) is not None:
        raise IdentityConflictError("Tenant code already exists")

    tenant = Tenant(tenant_code=code, name=name, status="active")
    repo.add_tenant(db, tenant)
    await db.flush()
    return tenant


async def rename_tenant(db: AsyncSession, *, tenant_id: int, name: str) -> Tenant:
    name = _display_name(name)
    tenant = await repo.get_tenant_by_id(db, tenant_id)
    if tenant is None:
        raise IdentityNotFoundError("Tenant not found")
    tenant.name = name
    await db.flush()
    return tenant


async def create_user(
    db: AsyncSession,
    *,
    tenant_id: int,
    username: str,
    password: str,
    email: str | None = None,
    nickname: str | None = None,
) -> User:
    username = _identifier(username, "username")
    # bcrypt has a 72-byte input limit, not a 72-character limit.
    if len(password) < 8 or len(password.encode("utf-8")) > 72 or "\x00" in password:
        raise IdentityValidationError(
            "Password must be at least 8 characters and at most 72 UTF-8 bytes, "
            "without NUL characters"
        )
    if email is not None and len(email) > 128:
        raise IdentityValidationError("Email must be at most 128 characters")
    if nickname is not None and len(nickname) > 64:
        raise IdentityValidationError("Nickname must be at most 64 characters")

    tenant = await repo.get_tenant_by_id(db, tenant_id)
    if tenant is None or tenant.status != "active":
        raise IdentityNotFoundError("Active tenant not found")
    if await repo.get_user_by_username(db, tenant_id, username) is not None:
        raise IdentityConflictError("Username already exists in this tenant")

    user = User(
        tenant_id=tenant_id,
        username=username,
        password_hash=await to_thread(hash_password, password),
        email=email,
        nickname=nickname,
        is_active=True,
    )
    repo.add_user(db, user)
    await db.flush()
    return user


async def get_user(db: AsyncSession, *, tenant_id: int, user_id: int) -> User:
    user = await repo.get_user_by_id(db, tenant_id, user_id)
    if user is None:
        raise IdentityNotFoundError("User not found")
    return user


async def list_users(
    db: AsyncSession, *, tenant_id: int, offset: int = 0, limit: int = 50
) -> list[User]:
    if offset < 0 or not 1 <= limit <= 100:
        raise IdentityValidationError("offset must be >= 0 and limit must be 1-100")
    return await repo.list_users(db, tenant_id, offset=offset, limit=limit)


async def set_user_active(
    db: AsyncSession, *, tenant_id: int, user_id: int, is_active: bool
) -> User:
    """Disable/enable a user without deleting related business history."""
    user = await get_user(db, tenant_id=tenant_id, user_id=user_id)
    user.is_active = is_active
    await db.flush()
    return user
