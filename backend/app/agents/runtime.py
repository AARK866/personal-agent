"""Single-turn LangGraph execution boundary for chat and background tasks.

Authorization, resource ownership, commits and memory remain caller concerns.
This runtime has no database dependency or persistent checkpointer.
"""
import asyncio
import logging
from contextlib import aclosing
from time import perf_counter
from typing import AsyncIterator, Literal
from uuid import uuid4

from httpx import TimeoutException
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents import graph
from app.agents.events import ExecutionResult, RuntimeExecutionError, TokenEvent
from app.agents.context import ContextBudgetError
from app.core.config import settings
from app.agents.history_summary import MAX_HISTORY_MESSAGES
from app.agents.nodes import text_content
from app.agents.state import AgentState

logger = logging.getLogger(__name__)
MAX_ID = 2**63 - 1


class HistoryMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    role: Literal["user", "assistant"]
    content: str


class ExecutionInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tenant_id: int = Field(strict=True, gt=0, le=MAX_ID)
    user_id: int = Field(strict=True, gt=0, le=MAX_ID)
    agent_id: int | None = Field(default=None, strict=True, gt=0, le=MAX_ID)
    conversation_id: int | None = Field(default=None, strict=True, gt=0, le=MAX_ID)
    task_id: int | None = Field(default=None, strict=True, gt=0, le=MAX_ID)
    user_input: str = Field(min_length=1, max_length=20000)
    system_prompt: str | None = None
    model_overrides: dict[str, object] = Field(default_factory=dict)
    history: tuple[HistoryMessage, ...] = ()

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.conversation_id is None) == (self.task_id is None):
            raise ValueError("Exactly one conversation_id or task_id is required")
        return self

    @property
    def thread_id(self) -> str:
        scope = (f"conversation-{self.conversation_id}" if self.conversation_id is not None
                 else f"task-{self.task_id}")
        return f"tenant-{self.tenant_id}-user-{self.user_id}-{scope}"

    def to_state(self, run_id: str) -> AgentState:
        return {
            "run_id": run_id, "tenant_id": self.tenant_id, "user_id": self.user_id,
            "agent_id": self.agent_id, "conversation_id": self.conversation_id,
            "task_id": self.task_id, "user_input": self.user_input,
            "system_prompt": self.system_prompt,
            "model_overrides": dict(self.model_overrides),
            "history": [message.model_dump() for message in self.history[-MAX_HISTORY_MESSAGES:]],
            "execution_status": "running",
        }


def _deadline() -> float:
    return asyncio.get_running_loop().time() + settings.agent_execution_timeout_seconds


def _check_deadline(deadline: float) -> None:
    if asyncio.get_running_loop().time() >= deadline:
        raise TimeoutError


def _failure_code(exc: Exception) -> str:
    if isinstance(exc, RuntimeExecutionError):
        return exc.code
    if isinstance(exc, (TimeoutError, TimeoutException)):
        return "execution_timeout"
    # The OpenAI-compatible SDK wraps transport timeouts in APITimeoutError.
    # Keep imports optional for isolated graph tests without provider packages.
    try:
        from openai import APITimeoutError
    except ImportError:
        pass
    else:
        if isinstance(exc, APITimeoutError):
            return "execution_timeout"
    if isinstance(exc, ContextBudgetError):
        return "context_budget_exceeded"
    return "graph_error"


def _answer(result) -> str:
    if not isinstance(result, dict) or result.get("execution_status") != "completed":
        raise RuntimeExecutionError("invalid_result")
    value = result.get("final_result")
    if not isinstance(value, str) or not value.strip():
        raise RuntimeExecutionError("empty_answer")
    return value


def _result(run_id, answer, started) -> ExecutionResult:
    return ExecutionResult(run_id, answer, max(0, int((perf_counter()-started)*1000)))


def _log(run_id, request, status, started, reason="none"):
    # Never log prompts, history, answers, credentials or provider exceptions.
    logger.info("agent_runtime run_id=%s scope=%s status=%s elapsed_ms=%d reason=%s",
                run_id, "chat" if request.conversation_id is not None else "task",
                status, int((perf_counter()-started)*1000), reason)


class AgentRuntime:
    """One graph execution per request, with a common result contract."""
    async def invoke(self, request: ExecutionInput) -> ExecutionResult:
        run_id, started = uuid4().hex, perf_counter()
        _log(run_id, request, "running", started)
        deadline = _deadline()
        try:
            async with asyncio.timeout_at(deadline):
                compiled = await graph.get_agent_graph()
                state = await compiled.ainvoke(
                    request.to_state(run_id),
                    config={"configurable": {"thread_id": request.thread_id}},
                )
            _check_deadline(deadline)
            result = _result(run_id, _answer(state), started)
        except asyncio.CancelledError:
            _log(run_id, request, "cancelled", started)
            raise
        except Exception as exc:
            code = _failure_code(exc)
            _log(run_id, request, "failed", started, code)
            raise RuntimeExecutionError(code) from None
        _log(run_id, request, "completed", started)
        return result

    async def stream(self, request: ExecutionInput) -> AsyncIterator[TokenEvent | ExecutionResult]:
        """Forward only response-node assistant text; complete from graph state.

        Tokens are provisional until the graph finishes. The final text must
        match the emitted tokens; a failed/abandoned run never emits completion.
        """
        run_id, started = uuid4().hex, perf_counter()
        _log(run_id, request, "running", started)
        parts: list[str] = []
        final = None
        deadline = _deadline()
        try:
            async with asyncio.timeout_at(deadline):
                compiled = await graph.get_agent_graph()
            _check_deadline(deadline)
            async with aclosing(compiled.astream(
                request.to_state(run_id),
                config={"configurable": {"thread_id": request.thread_id}},
                stream_mode=["messages", "updates"],
            )) as events:
                while True:
                    # Bound each graph await with the SAME absolute deadline.
                    # Never leave a timeout scope open across a yielded token:
                    # otherwise it could cancel the caller's ASGI send or DB work.
                    _check_deadline(deadline)
                    try:
                        async with asyncio.timeout_at(deadline):
                            mode, data = await anext(events)
                    except StopAsyncIteration:
                        break
                    _check_deadline(deadline)
                    if mode == "messages":
                        message, metadata = data
                        if metadata.get("langgraph_node") != "response" or not isinstance(message, AIMessage):
                            continue
                        content = text_content(message.content)
                        if content:
                            parts.append(content)
                            yield TokenEvent(content)
                    elif mode == "updates" and isinstance(data, dict) and "response" in data:
                        final = data["response"]
            _check_deadline(deadline)
            answer = _answer(final)
            if parts and "".join(parts) != answer:
                raise RuntimeExecutionError("stream_mismatch")
            result = _result(run_id, answer, started)
            if not parts:
                # Some compatible providers produce only a final response.
                yield TokenEvent(answer)
        except (asyncio.CancelledError, GeneratorExit):
            _log(run_id, request, "cancelled", started)
            raise
        except Exception as exc:
            code = _failure_code(exc)
            _log(run_id, request, "failed", started, code)
            raise RuntimeExecutionError(code) from None
        _log(run_id, request, "completed", started)
        yield result


agent_runtime = AgentRuntime()
