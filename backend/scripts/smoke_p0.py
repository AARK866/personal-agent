"""Read-only P0 acceptance against an already running development API.

No seed, migration, model call, role update, or resource creation. Credentials
are prompted, never placed on the command line or printed.
"""
import argparse
import getpass
import sys
import warnings
from urllib.parse import urlsplit

import httpx


class SmokeFailure(RuntimeError):
    pass


def checked(condition, step):
    if not condition:
        raise SmokeFailure(step)
    print(f"[PASS] {step}")


def validate_base_url(value: str) -> str:
    url = urlsplit(value)
    # Keep live credential submission on TLS or direct loopback HTTP only.
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.path not in ("", "/")
            or not (url.scheme == "https" or
                    (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}))):
        raise ValueError("Use an HTTPS origin or local loopback HTTP origin without a path")
    return value.rstrip("/")


def run(client: httpx.Client, tenant: str, username: str, password: str):
    def request(method, path, expected=200, **kwargs):
        try:
            result = client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise SmokeFailure(f"{method} {path}: connection failed") from None
        if result.status_code != expected:
            raise SmokeFailure(f"{method} {path}: expected {expected}, got {result.status_code}")
        return result

    def json_body(response):
        try:
            return response.json()
        except ValueError:
            raise SmokeFailure("API returned invalid JSON") from None

    for path in ("/health", "/ready"):
        body = json_body(request("GET", path))
        checked(isinstance(body, dict) and body.get("status") == "healthy"
                and isinstance(body.get("checks"), dict)
                and all(body["checks"].get(service) == "ok" for service in ("database", "redis")),
                f"{path}: database and Redis healthy")

    base = "/api/v1"
    for path in ("/auth/me", "/agents", "/conversations"):
        result = request("GET", base + path, 401)
        checked(result.headers.get("WWW-Authenticate", "").lower() == "bearer",
                f"{path}: unauthenticated request rejected")

    login = json_body(request("POST", base + "/auth/login", json={
        "tenant_code": tenant, "username": username, "password": password,
    }))
    token = login.get("access_token") if isinstance(login, dict) else None
    checked(isinstance(token, str) and bool(token) and login.get("token_type") == "bearer",
            "Login returns a bearer token")
    headers = {"Authorization": "Bearer " + token}
    me = json_body(request("GET", base + "/auth/me", headers=headers))
    profile = login.get("user", {})
    checked(isinstance(profile, dict) and profile.get("username") == username
            and isinstance(me, dict) and me.get("tenant_code") == tenant
            and type(me.get("tenant_id")) is int and me["tenant_id"] > 0
            and type(me.get("id")) is int and me["id"] > 0
            and me["tenant_id"] == profile.get("tenant_id")
            and me["id"] == profile.get("id")
            and isinstance(me.get("roles"), list) and "admin" in me["roles"]
            and isinstance(me.get("permissions"), list) and "*" in me["permissions"],
            "Identity, bootstrap administrator role and permission")

    agents = json_body(request("GET", base + "/agents", headers=headers))
    checked(isinstance(agents, list) and sum(
        isinstance(row, dict) and row.get("agent_code") == "personal-default"
        and row.get("status") == "active" for row in agents) == 1,
        "Exactly one active default agent")
    checked(isinstance(json_body(request("GET", base + "/conversations", headers=headers)), list),
            "Conversation list accessible")
    roles = json_body(request("GET", base + "/access-control/roles", headers=headers))
    checked(isinstance(roles, list) and any(isinstance(row, dict) and row.get("role_code") == "admin"
                                            for row in roles), "Administrator role management readable")
    print("P0 SMOKE: PASS (read-only live API; no model calls)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--tenant", default="demo")
    parser.add_argument("--username", default="admin")
    args = parser.parse_args()
    try:
        base_url = validate_base_url(args.base_url)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Administrator password: ")
        with httpx.Client(base_url=base_url, timeout=15, follow_redirects=False,
                          trust_env=False) as client:
            run(client, args.tenant, args.username, password)
    except (SmokeFailure, ValueError, EOFError, KeyboardInterrupt, getpass.GetPassWarning) as exc:
        # Only messages produced here, not response bodies or HTTP exceptions.
        print(f"P0 SMOKE: FAIL ({exc})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
