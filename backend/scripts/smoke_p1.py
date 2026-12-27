"""Opt-in P1 check against a running development API.

Creates one test conversation and invokes the configured model twice.
Never prints passwords, tokens, provider error bodies or model replies.
"""
import argparse
import getpass
import json
import sys
import warnings

import httpx

from scripts.smoke_p0 import SmokeFailure, checked, validate_base_url

BASE = "/api/v1"
FIRST = "P1 acceptance test: remember the word blue. Reply briefly."
SECOND = "P1 acceptance test: what word did I ask you to remember?"


def _positive_id(value):
    return type(value) is int and value > 0


def _json(response):
    try:
        return response.json()
    except ValueError:
        raise SmokeFailure("Invalid API JSON") from None


def parse_reply(lines, conversation_id):
    """Validate the same terminal contract consumed by the Vue client."""
    kind = ""
    data = []
    parts = []
    completion = None
    done = False

    for line in lines:
        if line.startswith(":"):
            continue
        if line:
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                text = line[5:]
                data.append(text[1:] if text.startswith(" ") else text)
            continue
        if not data:
            kind = ""
            continue
        if done:
            raise SmokeFailure("Unexpected event after done")
        try:
            value = json.loads("\n".join(data))
        except ValueError:
            raise SmokeFailure("Invalid SSE JSON") from None
        data = []
        if not isinstance(value, dict):
            raise SmokeFailure("Invalid SSE payload")
        if kind == "error":
            raise SmokeFailure("Stream returned an execution error")
        if kind == "token":
            if completion is not None or not isinstance(value.get("content"), str):
                raise SmokeFailure("Invalid token event")
            parts.append(value["content"])
        elif kind == "completed":
            if (completion is not None or value.get("conversation_id") != conversation_id
                    or not _positive_id(value.get("user_message_id"))
                    or not _positive_id(value.get("assistant_message_id"))
                    or not isinstance(value.get("run_id"), str) or not value["run_id"]):
                raise SmokeFailure("Invalid completion event")
            completion = value
        elif kind == "done":
            if completion is None or value.get("status") != "completed":
                raise SmokeFailure("Reply was not confirmed saved")
            done = True
        kind = ""
    if not done or completion is None or not "".join(parts).strip():
        raise SmokeFailure("SSE ended without a valid complete reply")
    return "".join(parts), completion


def run(client: httpx.Client, tenant: str, username: str, password: str):
    def request(method, path, **kwargs):
        try:
            response = client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise SmokeFailure(f"{method} {path}: connection failed") from None
        if response.status_code != 200:
            raise SmokeFailure(f"{method} {path}: expected 200, got {response.status_code}")
        return _json(response)

    login = request("POST", BASE + "/auth/login", json={
        "tenant_code": tenant, "username": username, "password": password,
    })
    token = login.get("access_token") if isinstance(login, dict) else None
    checked(isinstance(token, str) and bool(token) and login.get("token_type") == "bearer", "Login")
    headers = {"Authorization": "Bearer " + token}
    agents = request("GET", BASE + "/agents", headers=headers)
    default = [a for a in agents if isinstance(a, dict)
               and a.get("agent_code") == "personal-default" and a.get("status") == "active"
               and _positive_id(a.get("id"))] if isinstance(agents, list) else []
    checked(len(default) == 1, "Existing active default agent")
    conv = request("POST", BASE + "/conversations", headers=headers, params={
        "agent_id": default[0]["id"], "title": "P1 Day 12 acceptance test",
    })
    cid = conv.get("id") if isinstance(conv, dict) else None
    checked(_positive_id(cid), "Created dedicated test conversation")
    print(f"Test conversation ID: {cid}")
    path = f"{BASE}/conversations/{cid}"
    first = request("POST", path + "/messages", headers=headers,
                    json={"content": FIRST, "enable_memory": False})
    checked(isinstance(first, dict) and first.get("status") == "completed"
            and isinstance(first.get("answer"), str) and bool(first["answer"].strip()),
            "Normal reply completed")
    try:
        with client.stream("POST", path + "/stream", headers=headers,
                           json={"content": SECOND, "enable_memory": False}) as response:
            if response.status_code != 200:
                raise SmokeFailure(f"POST stream: expected 200, got {response.status_code}")
            if "text/event-stream" not in response.headers.get("content-type", "").lower():
                raise SmokeFailure("Expected SSE content type")
            answer, completion = parse_reply(response.iter_lines(), cid)
    except httpx.HTTPError:
        raise SmokeFailure("POST stream: connection failed") from None
    checked(bool(answer), "SSE reply completed with confirmation")
    page = request("GET", path + "/messages/page", headers=headers, params={"limit": 10})
    rows = page.get("items") if isinstance(page, dict) else None
    checked(isinstance(rows, list) and len(rows) == 4 and all(isinstance(row, dict) for row in rows)
            and [(r.get("role"), r.get("content")) for r in rows] == [
                ("user", FIRST), ("assistant", first["answer"]), ("user", SECOND), ("assistant", answer),
            ] and rows[2].get("id") == completion["user_message_id"]
            and rows[3].get("id") == completion["assistant_message_id"],
            "Both turns persisted; SSE text and IDs match the stored reply")
    checked(page.get("has_more") is False and page.get("next_before_id") is None, "Pagination contract")
    print("P1 SMOKE: PASS (test conversation retained; model calls performed)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--tenant", default="demo")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--timeout", type=int, default=180, help="HTTP read timeout in seconds")
    parser.add_argument("--execute", action="store_true", help="Allow test conversation creation and two model calls")
    args = parser.parse_args()
    if not args.execute:
        parser.error("--execute is required; this check writes test messages and may incur model charges")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    try:
        url = validate_base_url(args.base_url)
        print("Use a development instance. One test conversation will be retained and two model calls made.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Development account password: ")
        with httpx.Client(base_url=url, timeout=args.timeout, trust_env=False, follow_redirects=False) as client:
            run(client, args.tenant, args.username, password)
    except (SmokeFailure, ValueError, EOFError, KeyboardInterrupt, getpass.GetPassWarning) as exc:
        print(f"P1 SMOKE: FAIL ({exc})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
