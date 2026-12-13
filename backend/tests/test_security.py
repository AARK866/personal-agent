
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
