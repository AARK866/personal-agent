"""Password verification and access-token handling for the existing identity model."""

import re
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

# Preserve existing bcrypt hashes. Reject oversized inputs before calling bcrypt.
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
MAX_ID = 2**63 - 1


def validate_password(password: str) -> None:
    """Shared password input rule for creation and verification."""
    try:
        valid = (
            isinstance(password, str)
            and len(password) >= 8
            and len(password.encode("utf-8")) <= 72
            and "\x00" not in password
        )
    except UnicodeError:
        valid = False
    if not valid:
        raise ValueError(
            "Password must be at least 8 characters and at most 72 UTF-8 bytes, "
            "without NUL characters"
        )


def hash_password(password: str) -> str:
    validate_password(password)
    return pwd_context.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    """Return False for bad input, missing accounts, or unrecognized hashes."""
    try:
        validate_password(password)
    except ValueError:
        return False
    if not hashed:
        # Do comparable hashing work for a missing or disabled account.
        # This mitigates an obvious timing discrepancy, not all timing attacks.
        pwd_context.dummy_verify()
        return False
    try:
        return pwd_context.verify(password, hashed)
    except (ValueError, TypeError):
        pwd_context.dummy_verify()
        return False


def unauthorized(detail: str = "Invalid or expired token") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def create_access_token(subject: str, tenant_id: int, tenant_code: str, roles: list[str]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "tenant_id": tenant_id,
        "tenant_code": tenant_code,
        "roles": roles,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "type": "access",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """Validate the signature, mandatory claims, and application identity types."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require_exp": True, "require_iat": True, "require_sub": True},
        )
        now = int(datetime.now(timezone.utc).timestamp())
        iat, exp = payload["iat"], payload["exp"]
        if type(iat) is not int or type(exp) is not int:
            raise ValueError("invalid time claims")
        if not 0 <= iat <= now < exp or exp <= iat:
            raise ValueError("invalid token lifetime")

        subject = payload["sub"]
        tenant_id = payload["tenant_id"]
        tenant_code = payload["tenant_code"]
        roles = payload["roles"]
        if (
            not isinstance(subject, str)
            or re.fullmatch(r"[1-9][0-9]{0,18}", subject) is None
            or int(subject) > MAX_ID
        ):
            raise ValueError("invalid subject")
        if type(tenant_id) is not int or not 1 <= tenant_id <= MAX_ID:
            raise ValueError("invalid tenant id")
        if (
            not isinstance(tenant_code, str)
            or not tenant_code.strip()
            or len(tenant_code) > 64
        ):
            raise ValueError("invalid tenant code")
        if not isinstance(roles, list) or any(
            not isinstance(role, str) or not role.strip() or len(role) > 64
            for role in roles
        ):
            raise ValueError("invalid roles")
        if payload.get("type") != "access":
            raise ValueError("wrong token type")
        return payload
    except (JWTError, ValueError, KeyError, TypeError, OverflowError):
        raise unauthorized() from None
