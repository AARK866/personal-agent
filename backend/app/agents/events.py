"""Lightweight execution contracts shared by the Runtime and SSE transport."""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ExecutionResult:
    run_id: str
    answer: str
    elapsed_ms: int
    status: Literal["completed"] = "completed"


@dataclass(frozen=True)
class TokenEvent:
    content: str


class RuntimeExecutionError(RuntimeError):
    """Preserve only known error categories, never provider payloads."""

    _CODES = frozenset({
        "graph_error", "invalid_result", "empty_answer", "stream_mismatch",
        "execution_timeout", "context_budget_exceeded", "task_error",
    })

    def __init__(self, code: str):
        self.code = code if code in self._CODES else "graph_error"
        super().__init__(f"Agent execution failed ({self.code})")


def public_execution_failure(exc: Exception) -> tuple[int, str, str]:
    """Consistent, safe HTTP status, SSE code and user-facing message."""
    code = exc.code if isinstance(exc, RuntimeExecutionError) else None
    if code == "execution_timeout":
        return 504, "execution_timeout", "Agent 执行超时，请稍后重试"
    if code == "context_budget_exceeded":
        return 422, "context_budget_exceeded", "对话超出上下文预算，请缩短输入或检查 Agent 配置"
    return 502, "execution_failed", "Agent 执行失败，请稍后重试"
