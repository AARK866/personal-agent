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
