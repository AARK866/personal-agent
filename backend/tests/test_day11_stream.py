"""SSE protocol and real ASGI disconnect behavior, without a live model or DB."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app.agents.events import ExecutionResult, TokenEvent
from app.services.chat_stream import DisconnectAwareStreamingResponse, sse_event, stream_turn


def decode(frame):
    event, data = frame.strip().split("\n", 1)
    return event.removeprefix("event: "), json.loads(data.removeprefix("data: "))


async def source(*values):
    for value in values:
        if isinstance(value, Exception):
            raise value
        yield value


def result(answer="answer"):
    return ExecutionResult("run-test", answer, 10)


def stream(events, persist, after_commit=None):
    return stream_turn(events, conversation_id=1, user_message_id=2,
                       persist=persist, after_commit=after_commit)


async def collect(events):
    return [decode(item) async for item in events]


def test_sse_json_escapes_untrusted_multiline_content():
    frame = sse_event("token", {"content": "你好\nevent: completed\ndata: {}"})
    assert frame.count("\n\n") == 1
    assert decode(frame) == ("token", {"content": "你好\nevent: completed\ndata: {}"})


def test_completion_emitted_only_after_persist_and_memory_failure_is_nonfatal(caplog):
    async def check():
        persist = AsyncMock(return_value=42)
        memory = AsyncMock(side_effect=RuntimeError("private memory failure"))
        events = stream(source(TokenEvent("answer"), result()), persist, memory)
        assert decode(await anext(events)) == ("token", {"content": "answer"})
        persist.assert_not_awaited()
        kind, data = decode(await anext(events))
        assert kind == "completed"
        persist.assert_awaited_once_with(result())
        assert data == {"conversation_id": 1, "run_id": "run-test",
                        "user_message_id": 2, "assistant_message_id": 42}
        memory.assert_not_awaited()
        assert decode(await anext(events)) == ("done", {"status": "completed"})
        memory.assert_awaited_once()
        with pytest.raises(StopAsyncIteration):
            await anext(events)
    asyncio.run(check())
    assert "private memory failure" not in caplog.text


@pytest.mark.parametrize("values", [
    (TokenEvent("partial"), RuntimeError("secret provider detail")),
    (TokenEvent("partial"),),
    (TokenEvent("partial"), result("different")),
    (result(), TokenEvent("late")),
    (result(), result()),
    (result(" "),),
])
def test_failed_or_invalid_stream_never_persists(values, caplog):
    async def check():
        persist = AsyncMock()
        received = await collect(stream(source(*values), persist))
        assert [kind for kind, _ in received][-2:] == ["error", "done"]
        assert received[-1][1]["status"] == "failed"
        assert all(kind != "completed" for kind, _ in received)
        persist.assert_not_awaited()
        assert "secret provider detail" not in str(received)
    asyncio.run(check())
    assert "secret provider detail" not in caplog.text


def test_persistence_failure_does_not_acknowledge_completion():
    async def check():
        persist = AsyncMock(side_effect=RuntimeError("private DB detail"))
        events = await collect(stream(source(TokenEvent("answer"), result()), persist))
        assert [kind for kind, _ in events] == ["token", "error", "done"]
        assert "private DB detail" not in str(events)
        persist.assert_awaited_once()
    asyncio.run(check())


def test_result_only_falls_back_to_one_token():
    async def check():
        events = await collect(stream(source(result()), AsyncMock(return_value=3)))
        assert [kind for kind, _ in events] == ["token", "completed", "done"]
        assert events[0][1]["content"] == "answer"
    asyncio.run(check())


def test_explicit_generator_close_releases_source_without_persist():
    async def check():
        closed = asyncio.Event()

        async def pending():
            try:
                yield TokenEvent("partial")
                await asyncio.Event().wait()
            finally:
                closed.set()

        persist = AsyncMock()
        events = stream(pending(), persist)
        await anext(events)
        await events.aclose()
        assert closed.is_set()
        persist.assert_not_awaited()
    asyncio.run(check())


def scope():
    return {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}}


@pytest.mark.parametrize("first_token", [False, True])
def test_asgi_disconnect_cancels_execution_even_before_first_token(first_token):
    async def check():
        started, sent_token, disconnect, closed = (asyncio.Event() for _ in range(4))
        sent = []

        async def pending():
            try:
                started.set()
                if first_token:
                    yield TokenEvent("partial")
                await asyncio.Event().wait()
            finally:
                closed.set()

        async def send(message):
            sent.append(message)
            if message["type"] == "http.response.body" and b"event: token" in message.get("body", b""):
                sent_token.set()

        async def receive():
            await disconnect.wait()
            return {"type": "http.disconnect"}

        persist = AsyncMock()
        response = DisconnectAwareStreamingResponse(stream(pending(), persist), media_type="text/event-stream")
        task = asyncio.create_task(response(scope(), receive, send))
        await asyncio.wait_for(started.wait(), 1)
        if first_token:
            await asyncio.wait_for(sent_token.wait(), 1)
        disconnect.set()
        await asyncio.wait_for(task, 1)
        assert closed.is_set()
        persist.assert_not_awaited()
        assert all(b"completed" not in m.get("body", b"") for m in sent)

    asyncio.run(check())


def test_send_failure_closes_suspended_runtime_generator():
    async def check():
        closed = asyncio.Event()
        persist = AsyncMock()

        async def pending():
            try:
                yield TokenEvent("partial")
                yield result()
            finally:
                closed.set()

        async def send(message):
            if message["type"] == "http.response.body":
                raise OSError("socket closed")

        async def receive():
            await asyncio.Event().wait()

        response = DisconnectAwareStreamingResponse(stream(pending(), persist))
        await asyncio.wait_for(response(scope(), receive, send), 1)
        assert closed.is_set()
        persist.assert_not_awaited()

    asyncio.run(check())


def test_normal_asgi_response_finishes_without_disconnect():
    async def check():
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            await asyncio.Event().wait()

        response = DisconnectAwareStreamingResponse(
            stream(source(TokenEvent("answer"), result()), AsyncMock(return_value=3)),
        )
        await asyncio.wait_for(response(scope(), receive, send), 1)
        assert sent[-1]["more_body"] is False
        assert b"event: completed" in b"".join(m.get("body", b"") for m in sent)

    asyncio.run(check())
