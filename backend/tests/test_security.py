from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from jose import jwt
from pydantic import ValidationError

from app.core import security
from app.core.config import Settings


from app.core.security import hash_password, verify_password, create_access_token, decode_token


def test_password_hash_roundtrip():
    hashed = hash_password("StrongPassword123!")
    assert verify_password("StrongPassword123!", hashed)
    assert not verify_password("wrong", hashed)

def test_jwt_roundtrip():
    token = create_access_token("1", 1, "demo", ["admin"])
    payload = decode_token(token)
    assert payload["sub"] == "1"
    assert payload["tenant_id"] == 1


@pytest.fixture
def claims(monkeypatch):
    monkeypatch.setattr(security.settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(security.settings, "jwt_secret_key", "test-only-signing-key-32-characters")
    now = int(datetime.now(timezone.utc).timestamp())
    return {
        "sub": "1", "tenant_id": 1, "tenant_code": "demo", "roles": ["admin"],
        "type": "access", "iat": now - 10, "exp": now + 600,
    }


def sign(claims, *, key=None, algorithm="HS256"):
    return jwt.encode(claims, key or security.settings.jwt_secret_key, algorithm=algorithm)


def assert_token_rejected(token):
    with pytest.raises(HTTPException) as exc:
        decode_token(token)
    assert exc.value.status_code == 401
    assert exc.value.headers["WWW-Authenticate"] == "Bearer"
    assert exc.value.detail == "Invalid or expired token"


@pytest.mark.parametrize("missing", ["sub", "tenant_id", "tenant_code", "roles", "type", "iat", "exp"])
def test_token_missing_claim(claims, missing):
    del claims[missing]
    assert_token_rejected(sign(claims))


@pytest.mark.parametrize("field,value", [
    ("sub", "0"), ("sub", "abc"), ("sub", str(2**63)),
    ("sub", 1), ("tenant_id", True), ("tenant_id", "1"),
    ("tenant_id", 0), ("tenant_id", 2**63), ("tenant_code", ""),
    ("tenant_code", 123), ("roles", "admin"), ("roles", [1]),
    ("type", "refresh"), ("iat", None), ("iat", True),
    ("exp", None), ("exp", "9999999999"), ("exp", 9999999999.5),
])
def test_invalid_claim_type_or_value(claims, field, value):
    claims[field] = value
    assert_token_rejected(sign(claims))


def test_expiry_boundary_and_future_issue_time(claims):
    now = int(datetime.now(timezone.utc).timestamp())
    for expired_at in (now - 1, now):
        assert_token_rejected(sign(dict(claims, exp=expired_at)))
    assert_token_rejected(sign(dict(claims, iat=now + 60, exp=now + 600)))


def test_reject_wrong_signature_wrong_algorithm_and_malformed_token(claims):
    assert_token_rejected(sign(claims, key="other-signing-key"))
    assert_token_rejected(sign(claims, algorithm="HS384"))
    assert_token_rejected("not-a-token")


def test_valid_claims_remain_compatible(claims):
    assert decode_token(sign(claims)) == claims


def test_password_rejects_bcrypt_truncation():
    password = "a" * 72
    hashed = hash_password(password)
    assert verify_password(password, hashed)
    assert not verify_password(password + "unexpected", hashed)
    assert not verify_password("汉" * 25, hashed)


@pytest.mark.parametrize("password", ["short", "汉" * 25, "abc\x00defgh"])
def test_hash_rejects_invalid_password(password):
    with pytest.raises(ValueError):
        hash_password(password)


@pytest.mark.parametrize("bad_hash", [None, "", "invalid-hash", "$2b$abcd"])
def test_password_verifier_fails_closed_for_invalid_hash(bad_hash):
    assert verify_password("StrongPassword123!", bad_hash) is False


def test_unsupported_jwt_algorithm_rejected_by_settings():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_algorithm="none")
