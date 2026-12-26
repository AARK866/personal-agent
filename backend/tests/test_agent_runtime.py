"""Runtime contracts, graph lifecycle, stream consistency, and error hygiene."""
import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from pydantic import ValidationError

from app.agents import graph, nodes
from app.agents.runtime import (
    ExecutionInput, ExecutionResult, RuntimeExecutionError, TokenEvent, agent_runtime,
)


def request(**changes):
    values = dict(tenant_id=1, user_id=2, agent_id=3, conversation_id=4,
                  user_input="private user prompt", system_prompt="private system prompt")
    return ExecutionInput(**(values | changes))


def completed(answer):
    return {"final_result": answer, "execution_status": "completed"}


def fake_graph(monkeypatch, *, output=None, events=()):
    async def stream(*args, **kwargs):
        for event in events:
            if isinstance(event, Exception):
                raise event
            yield event
    fake = SimpleNamespace(ainvoke=AsyncMock(return_value=output), astream=stream)
    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=fake))
    return fake


def messages(content, *, node="response", cls=AIMessageChunk):
    return "messages", (cls(content=content), {"langgraph_node": node})


def update(answer):
    return "updates", {"response": completed(answer)}


@pytest.mark.parametrize("changes", [
    {"tenant_id": 0}, {"user_id": True}, {"tenant_id": "1"},
    {"agent_id": -1}, {"conversation_id": None}, {"task_id": 5},
    {"user_input": ""}, {"user_input": "x"*20001},
    {"history": [{"role": "system", "content": "untrusted"}]},
    {"execution_status": "completed"},
])
def test_input_validation(changes):
    with pytest.raises(ValidationError):
        request(**changes)


def test_state_is_scoped_and_history_copied_and_bounded():
    history = [{"role": "user", "content": str(i)} for i in range(105)]
    inp = request(history=history, model_overrides={"model": "tenant-model", "temperature": 0.3})
    state = inp.to_state("run-test")
    assert state["run_id"] == "run-test"
    assert state["execution_status"] == "running"
    assert state["model_overrides"] == {"model": "tenant-model", "temperature": 0.3}
    assert state["tenant_id"] == 1 and state["user_id"] == 2
    assert [item["content"] for item in state["history"]] == [str(i) for i in range(5, 105)]
    state["history"][0]["content"] = "mutated"
    assert inp.to_state("other")["history"][0]["content"] == "5"
    assert inp.thread_id == "tenant-1-user-2-conversation-4"
    assert request(conversation_id=None, task_id=4).thread_id == "tenant-1-user-2-task-4"
    assert request(tenant_id=2).thread_id != inp.thread_id
    assert request(user_id=3).thread_id != inp.thread_id


@pytest.mark.asyncio
async def test_invoke_contract_and_unique_run_id(monkeypatch, caplog):
    fake = fake_graph(monkeypatch, output=completed("private answer"))
    inp = request()
    with caplog.at_level(logging.INFO, logger="app.agents.runtime"):
        first, second = await asyncio.gather(agent_runtime.invoke(inp), agent_runtime.invoke(inp))
    assert first.answer == second.answer == "private answer"
    assert first.status == "completed" and first.elapsed_ms >= 0
    assert first.run_id != second.run_id
    for call in fake.ainvoke.await_args_list:
        state = call.args[0]
        assert state["execution_status"] == "running"
        assert call.kwargs["config"]["configurable"]["thread_id"] == inp.thread_id
    assert "status=running" in caplog.text and "status=completed" in caplog.text
    assert "private user prompt" not in caplog.text
    assert "private system prompt" not in caplog.text
    assert "private answer" not in caplog.text


@pytest.mark.parametrize("output,code", [
    (None, "invalid_result"), ({"final_result": "answer"}, "invalid_result"),
    ({"final_result": "answer", "execution_status": "failed"}, "invalid_result"),
    (completed(""), "empty_answer"), (completed("  \n"), "empty_answer"),
    (completed(["not a text result"]), "empty_answer"),
])
@pytest.mark.asyncio
async def test_invalid_graph_results_fail_closed(monkeypatch, output, code):
    fake_graph(monkeypatch, output=output)
    with pytest.raises(RuntimeExecutionError) as exc:
        await agent_runtime.invoke(request())
    assert exc.value.code == code


@pytest.mark.asyncio
async def test_invoke_provider_error_is_safe(monkeypatch, caplog):
    fake = fake_graph(monkeypatch)
    fake.ainvoke.side_effect = RuntimeError("private-provider-credential")
    with caplog.at_level(logging.INFO, logger="app.agents.runtime"):
        with pytest.raises(RuntimeExecutionError, match="graph_error") as exc:
            await agent_runtime.invoke(request())
    assert "private-provider-credential" not in str(exc.value)
    assert "private-provider-credential" not in caplog.text
    assert "status=failed" in caplog.text


@pytest.mark.asyncio
async def test_stream_only_response_text_and_matches_final(monkeypatch):
    fake_graph(monkeypatch, events=[
        messages("ignore", node="other"), messages("ignore", cls=HumanMessage),
        messages([{"type": "reasoning", "reasoning": "private"}, {"type": "text", "text": "hello"}]),
        messages(" world "), update("hello world "),
    ])
    events = [event async for event in agent_runtime.stream(request())]
    assert events[:-1] == [TokenEvent("hello"), TokenEvent(" world ")]
    assert isinstance(events[-1], ExecutionResult)
    assert events[-1].answer == "hello world "


@pytest.mark.asyncio
async def test_stream_final_only_provider_fallback(monkeypatch):
    fake_graph(monkeypatch, events=[update("answer")])
    events = [event async for event in agent_runtime.stream(request())]
    assert events[0] == TokenEvent("answer")
    assert events[1].answer == "answer"


@pytest.mark.parametrize("events,code", [
    ([messages("partial")], "invalid_result"),
    ([messages("partial"), update("different")], "stream_mismatch"),
    ([messages("partial"), RuntimeError("private-exception")], "graph_error"),
    ([update("  ")], "empty_answer"),
])
@pytest.mark.asyncio
async def test_stream_failure_never_emits_completion(monkeypatch, events, code):
    fake_graph(monkeypatch, events=events)
    received = []
    with pytest.raises(RuntimeExecutionError) as exc:
        async for event in agent_runtime.stream(request()):
            received.append(event)
    assert exc.value.code == code
    assert all(isinstance(event, TokenEvent) for event in received)


@pytest.mark.asyncio
async def test_consumer_close_releases_graph_and_logs_cancelled(monkeypatch, caplog):
    closed = []
    async def stream(*args, **kwargs):
        try:
            yield messages("first")
            yield update("first")
        finally:
            closed.append(True)
    monkeypatch.setattr(graph, "get_agent_graph", AsyncMock(return_value=SimpleNamespace(astream=stream)))
    with caplog.at_level(logging.INFO, logger="app.agents.runtime"):
        execution = agent_runtime.stream(request())
        assert await anext(execution) == TokenEvent("first")
        await execution.aclose()
    assert closed == [True]
    assert "status=cancelled" in caplog.text
    assert "status=completed" not in caplog.text


@pytest.mark.asyncio
async def test_invoke_cancel_propagates(monkeypatch, caplog):
    fake = fake_graph(monkeypatch)
    fake.ainvoke.side_effect = asyncio.CancelledError
    with caplog.at_level(logging.INFO, logger="app.agents.runtime"):
        with pytest.raises(asyncio.CancelledError):
            await agent_runtime.invoke(request())
    assert "status=cancelled" in caplog.text


@pytest.mark.asyncio
async def test_real_node_builds_history_and_extracts_text(monkeypatch):
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=[
        {"type": "text", "text": "ok"}, {"type": "reasoning", "reasoning": "private"},
    ])))
    monkeypatch.setattr(nodes, "build_chat_model", lambda *_args, **_kwargs: model)
    state = request(history=[{"role": "user", "content": "old question"},
                             {"role": "assistant", "content": "old answer"}]).to_state("test")
    node_result = await nodes.response_node(state)
    assert node_result["final_result"] == "ok"
    assert node_result["execution_status"] == "completed"
    assert node_result["context_usage"]["dropped_history_messages"] == 0
    prompt = model.ainvoke.await_args.args[0]
    assert [x.type for x in prompt] == ["system", "human", "ai", "human"]
    assert [x.content for x in prompt] == [
        "private system prompt", "old question", "old answer", "private user prompt",
    ]
