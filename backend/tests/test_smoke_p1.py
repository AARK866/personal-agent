"""P1 smoke-tool tests use HTTPX MockTransport; no live service or model calls."""
import contextlib
import io
import json
import unittest

import httpx

from scripts.smoke_p0 import SmokeFailure
from scripts.smoke_p1 import FIRST, SECOND, parse_reply, run


def frame(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data)}\n\n"


def successful_frames():
    return (frame("token", {"content": "private second reply"})
            + frame("completed", {"conversation_id": 10, "run_id": "r", "user_message_id": 3,
                                  "assistant_message_id": 4})
            + frame("done", {"status": "completed"}))


class SmokeP1Test(unittest.TestCase):
    def test_parse_success(self):
        answer, result = parse_reply(successful_frames().splitlines(), 10)
        self.assertEqual(answer, "private second reply")
        self.assertEqual(result["assistant_message_id"], 4)

    def test_parse_short_or_error_stream(self):
        for text in (frame("token", {"content": "partial"}),
                     frame("error", {"message": "private provider detail"}),
                     frame("done", {"status": "completed"}),
                     successful_frames().replace('"conversation_id": 10', '"conversation_id": 11')):
            with self.subTest(text=text[:10]), self.assertRaises(SmokeFailure) as raised:
                parse_reply(text.splitlines(), 10)
            self.assertNotIn("private provider detail", str(raised.exception))

    def test_full_mock_http_sequence(self):
        methods = []

        def handler(req):
            path = req.url.path
            methods.append((req.method, path))
            if path.endswith("/auth/login"):
                return httpx.Response(200, json={"access_token": "private-token", "token_type": "bearer"})
            self.assertEqual(req.headers["Authorization"], "Bearer private-token")
            if path.endswith("/agents"):
                return httpx.Response(200, json=[{"id": 2, "agent_code": "personal-default", "status": "active"}])
            if path.endswith("/conversations"):
                self.assertEqual(req.url.params["agent_id"], "2")
                return httpx.Response(200, json={"id": 10})
            if path.endswith("/messages"):
                self.assertEqual(json.loads(req.content), {"content": FIRST, "enable_memory": False})
                return httpx.Response(200, json={"answer": "private first reply", "status": "completed"})
            if path.endswith("/stream"):
                self.assertEqual(json.loads(req.content), {"content": SECOND, "enable_memory": False})
                return httpx.Response(200, text=successful_frames(), headers={"content-type": "text/event-stream"})
            if path.endswith("/messages/page"):
                return httpx.Response(200, json={"items": [
                    {"id": 1, "role": "user", "content": FIRST},
                    {"id": 2, "role": "assistant", "content": "private first reply"},
                    {"id": 3, "role": "user", "content": SECOND},
                    {"id": 4, "role": "assistant", "content": "private second reply"},
                ], "has_more": False, "next_before_id": None})
            raise AssertionError("Unexpected endpoint")

        out = io.StringIO()
        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
            with contextlib.redirect_stdout(out):
                run(client, "demo", "admin", "private-password")
        self.assertEqual(len(methods), 6)
        self.assertIn("P1 SMOKE: PASS", out.getvalue())
        self.assertNotIn("private-", out.getvalue())

    def test_http_failure_does_not_leak_body(self):
        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(
            lambda _: httpx.Response(401, json={"detail": "private error body"})
        )) as client, self.assertRaises(SmokeFailure) as raised:
            run(client, "demo", "admin", "private-password")
        self.assertIn("401", str(raised.exception))
        self.assertNotIn("private error body", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
