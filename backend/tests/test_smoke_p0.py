"""The live API smoke CLI fails closed and never prints secrets."""
import httpx
import pytest

from scripts.smoke_p0 import SmokeFailure, run, validate_base_url


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000/", "http://localhost:8000", "http://[::1]:8000",
    "https://development.example",
])
def test_valid_base_url(url):
    assert validate_base_url(url) == url.rstrip("/")


@pytest.mark.parametrize("url", [
    "http://development.example", "http://localhost@other.example",
    "https://user:secret@localhost", "https://localhost/api",
    "https://localhost?token=secret", "https://localhost/#fragment", "file:///api",
])
def test_invalid_base_url(url):
    with pytest.raises(ValueError):
        validate_base_url(url)


def make_handler(*, fail_path=None, fail_status=503):
    def handle(request):
        path = request.url.path
        authenticated = request.headers.get("Authorization") == "Bearer fake-token"
        if path == fail_path:
            return httpx.Response(fail_status, json={"error": "fake-sensitive-detail"})
        if path in ("/health", "/ready"):
            return httpx.Response(200, json={
                "status": "healthy", "checks": {"database": "ok", "redis": "ok"},
            })
        if path.endswith("/auth/login"):
            assert request.method == "POST"
            return httpx.Response(200, json={
                "access_token": "fake-token", "token_type": "bearer",
                "user": {"id": 1, "tenant_id": 2, "username": "admin"},
            })
        assert request.method == "GET"
        if not authenticated:
            return httpx.Response(401, headers={"WWW-Authenticate": "Bearer"})
        if path.endswith("/auth/me"):
            return httpx.Response(200, json={
                "id": 1, "tenant_id": 2, "tenant_code": "demo",
                "roles": ["admin"], "permissions": ["*"],
            })
        if path.endswith("/agents"):
            return httpx.Response(200, json=[{"agent_code": "personal-default", "status": "active"}])
        if path.endswith("/conversations"):
            return httpx.Response(200, json=[])
        if path.endswith("/roles"):
            return httpx.Response(200, json=[{"role_code": "admin"}])
        raise AssertionError("Unexpected endpoint")
    return handle


def test_smoke_success_is_read_only_and_never_prints_token(capsys):
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(make_handler())) as client:
        run(client, "demo", "admin", "fake-password")
    output = capsys.readouterr().out
    assert "P0 SMOKE: PASS" in output
    assert "fake-token" not in output
    assert "fake-password" not in output


@pytest.mark.parametrize("path,status", [
    ("/ready", 503), ("/api/v1/auth/login", 401), ("/api/v1/auth/login", 302),
])
def test_smoke_error_reports_status_without_response_body(path, status):
    handler = make_handler(fail_path=path, fail_status=status)
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(SmokeFailure) as exc:
            run(client, "demo", "admin", "fake-password")
    assert str(status) in str(exc.value)
    assert "fake-sensitive-detail" not in str(exc.value)


def test_smoke_rejects_degraded_health_even_with_http_200():
    def handler(_request):
        return httpx.Response(200, json={"status": "degraded", "checks": {"database": "error"}})

    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(SmokeFailure, match="healthy"):
            run(client, "demo", "admin", "fake-password")
