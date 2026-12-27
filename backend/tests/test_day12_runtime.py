"""P1 gate: absolute graph deadlines, safe failures and multi-turn continuity."""
import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from app.agents import graph, nodes
from app.agents.events import public_execution_failure
from app.agents.runtime import ExecutionInput, ExecutionResult, RuntimeExecutionError, TokenEvent, agent_runtime
from app.agents.model_manager import ModelManager
from app.core.config import Settings, settings
from app.services.chat_stream import stream_turn


def request(**kwargs):
    data = {"tenant_id": 1, "user_id": 2, "agent_id": 3, "conversation_id": 4,
            "user_input": "current prompt", "system_prompt": "system prompt"}
    return ExecutionInput(**(data | kwargs))


def message(content):
    return "messages", (AIMessageChunk(content=content), {"langgraph_node": "response"})


def update(answer):
    return "updates", {"response": {"execution_status": "completed", "final_result": answer}}


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 10)
    monkeypatch.setattr(settings, "llm_context_window_tokens", 8192)
    monkeypatch.setattr(settings, "llm_output_reserve_tokens", 1024)


def install_fake(monkeypatch, **methods):
    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=SimpleNamespace(**methods)))


def test_new_settings_from_env(monkeypatch):
    monkeypatch.setenv("AGENT_EXECUTION_TIMEOUT_SECONDS", "80")
    monkeypatch.setenv("CHAT_MEMORY_TIMEOUT_SECONDS", "5")
    config = Settings(_env_file=None)
    assert config.agent_execution_timeout_seconds == 80
    assert config.chat_memory_timeout_seconds == 5


@pytest.mark.parametrize("field", ["agent_execution_timeout_seconds", "chat_memory_timeout_seconds"])
def test_nonpositive_timeout_rejected(field):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: 0})


def test_model_config_repr_hides_key(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "private-test-key")
    cfg = ModelManager().resolve()
    assert cfg.api_key == "private-test-key"
    assert "private-test-key" not in repr(cfg)


def test_unknown_runtime_error_code_is_sanitized():
    exc = RuntimeExecutionError("private-provider-body")
    assert exc.code == "graph_error"
    assert "private-provider-body" not in str(exc)


@pytest.mark.parametrize("scope", ["conversation", "task"])
def test_invoke_total_deadline_releases_slow_graph(monkeypatch, caplog, scope):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.08)

    async def check():
        closed = asyncio.Event()

        async def invoke(*args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

        install_fake(monkeypatch, ainvoke=invoke)
        inp = request() if scope == "conversation" else request(conversation_id=None, task_id=4)
        with pytest.raises(RuntimeExecutionError, match="execution_timeout"):
            await asyncio.wait_for(agent_runtime.invoke(inp), 2)
        assert closed.is_set()

    with caplog.at_level(logging.INFO, logger="app.agents.runtime"):
        asyncio.run(check())
    assert "reason=execution_timeout" in caplog.text
    assert "status=completed" not in caplog.text


@pytest.mark.parametrize("streaming", [False, True])
def test_graph_setup_is_also_bounded(monkeypatch, streaming):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.08)

    async def slow_setup():
        await asyncio.Event().wait()

    monkeypatch.setattr(graph, "get_agent_graph", slow_setup)

    async def check():
        with pytest.raises(RuntimeExecutionError, match="execution_timeout"):
            if streaming:
                await asyncio.wait_for(anext(agent_runtime.stream(request())), 2)
            else:
                await asyncio.wait_for(agent_runtime.invoke(request()), 2)

    asyncio.run(check())


@pytest.mark.parametrize("partial", [False, True])
def test_timeout_sse_never_persists_partial_reply(monkeypatch, partial):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.08)

    async def check():
        closed = asyncio.Event()

        async def source(*args, **kwargs):
            try:
                if partial:
                    yield message("partial")
                await asyncio.Event().wait()
            finally:
                closed.set()

        install_fake(monkeypatch, astream=source)
        persist = AsyncMock()

        async def collect():
            return [frame async for frame in stream_turn(
                agent_runtime.stream(request()), conversation_id=4,
                user_message_id=5, persist=persist)]

        frames = await asyncio.wait_for(collect(), 2)
        assert closed.is_set()
        persist.assert_not_awaited()
        kinds = [frame.splitlines()[0].removeprefix("event: ") for frame in frames]
        assert kinds == (["token"] if partial else []) + ["error", "done"]
        error = json.loads(frames[-2].splitlines()[1].removeprefix("data: "))
        assert error["code"] == "execution_timeout" and error["user_message_id"] == 5
        assert json.loads(frames[-1].splitlines()[1].removeprefix("data: ")) == {"status": "failed"}

    asyncio.run(check())


def test_stream_deadline_is_not_left_armed_in_consumer(monkeypatch):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.10)

    async def check():
        closed = asyncio.Event()

        async def source(*args, **kwargs):
            try:
                yield message("first")
                yield update("first")
            finally:
                closed.set()

        install_fake(monkeypatch, astream=source)
        events = agent_runtime.stream(request())
        assert await anext(events) == TokenEvent("first")
        # A suspended generator must not cancel the caller's unrelated work.
        await asyncio.sleep(0.16)
        with pytest.raises(RuntimeExecutionError, match="execution_timeout"):
            await anext(events)
        assert closed.is_set()

    asyncio.run(check())


def test_total_budget_is_not_reset_for_each_token(monkeypatch):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.13)

    async def check():
        async def source(*args, **kwargs):
            for _ in range(10):
                await asyncio.sleep(0.035)
                yield message("x")
            yield update("x" * 10)

        install_fake(monkeypatch, astream=source)
        received = []
        with pytest.raises(RuntimeExecutionError, match="execution_timeout"):
            async for event in agent_runtime.stream(request()):
                received.append(event)
        assert 0 < len(received) < 10
        assert all(isinstance(event, TokenEvent) for event in received)

    asyncio.run(check())


@pytest.mark.parametrize("streaming", [False, True])
def test_real_graph_rejects_overbudget_input_before_model(monkeypatch, streaming):
    monkeypatch.setattr(settings, "llm_context_window_tokens", 1024)
    monkeypatch.setattr(settings, "llm_output_reserve_tokens", 900)
    model = AsyncMock()
    monkeypatch.setattr(nodes, "build_chat_model", lambda *_: model)
    graph._compile_graph.cache_clear()

    async def check():
        inp = request(user_input="长" * 1000)
        with pytest.raises(RuntimeExecutionError, match="context_budget_exceeded"):
            if streaming:
                await anext(agent_runtime.stream(inp))
            else:
                await agent_runtime.invoke(inp)
        model.ainvoke.assert_not_awaited()

    try:
        asyncio.run(check())
    finally:
        graph._compile_graph.cache_clear()


def test_real_graph_multiturn_continuity_and_new_session_isolation(monkeypatch):
    prompts = []

    class CapturingModel:
        async def ainvoke(self, messages):
            prompts.append([(m.type, m.content) for m in messages])
            return AIMessage(content=f"answer-{len(prompts)}")

    monkeypatch.setattr(nodes, "build_chat_model", lambda *_: CapturingModel())
    graph._compile_graph.cache_clear()

    async def check():
        first = await agent_runtime.invoke(request(user_input="remember blue"))
        history = [{"role": "user", "content": "remember blue"},
                   {"role": "assistant", "content": first.answer}]
        events = [e async for e in agent_runtime.stream(
            request(user_input="what color?", history=history))]
        assert isinstance(events[-1], ExecutionResult)
        assert events[-1].answer == "answer-2"
        isolated = await agent_runtime.invoke(request(conversation_id=99, user_input="new conversation"))
        assert isolated.answer == "answer-3"
        assert prompts[1] == [("system", "system prompt"), ("human", "remember blue"),
                              ("ai", "answer-1"), ("human", "what color?")]
        assert prompts[2] == [("system", "system prompt"), ("human", "new conversation")]

    try:
        asyncio.run(check())
    finally:
        graph._compile_graph.cache_clear()


@pytest.mark.parametrize("exc,status,code", [
    (RuntimeExecutionError("execution_timeout"), 504, "execution_timeout"),
    (RuntimeExecutionError("context_budget_exceeded"), 422, "context_budget_exceeded"),
    (RuntimeExecutionError("graph_error"), 502, "execution_failed"),
    (RuntimeError("private request payload"), 502, "execution_failed"),
])
def test_public_failure_is_safe_and_consistent(exc, status, code):
    got_status, got_code, message = public_execution_failure(exc)
    assert (got_status, got_code) == (status, code)
    assert "private request payload" not in message


@pytest.mark.parametrize("streaming", [False, True])
def test_real_langgraph_deadline_cancels_slow_model(monkeypatch, streaming):
    monkeypatch.setattr(settings, "agent_execution_timeout_seconds", 0.30)
    graph._compile_graph.cache_clear()
    graph._compile_graph()

    async def check():
        started, closed = asyncio.Event(), asyncio.Event()

        class SlowModel:
            async def ainvoke(self, messages):
                try:
                    started.set()
                    await asyncio.Event().wait()
                finally:
                    closed.set()

        monkeypatch.setattr(nodes, "build_chat_model", lambda *_: SlowModel())
        with pytest.raises(RuntimeExecutionError, match="execution_timeout"):
            if streaming:
                await asyncio.wait_for(anext(agent_runtime.stream(request())), 3)
            else:
                await asyncio.wait_for(agent_runtime.invoke(request()), 3)
        assert started.is_set()
        await asyncio.wait_for(closed.wait(), 1)

    try:
        asyncio.run(check())
    finally:
        graph._compile_graph.cache_clear()


def test_sdk_transport_timeout_maps_to_safe_timeout_error(monkeypatch):
    import httpx

    async def check():
        install_fake(monkeypatch, ainvoke=AsyncMock(side_effect=httpx.ReadTimeout("private timeout detail")))
        with pytest.raises(RuntimeExecutionError, match="execution_timeout") as raised:
            await agent_runtime.invoke(request())
        assert "private timeout detail" not in str(raised.value)

    asyncio.run(check())
