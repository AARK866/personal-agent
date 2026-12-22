"""The graph's internal state contract, not a public API or persistence model."""
from typing import Literal, TypedDict


class HistoryItem(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class AgentState(TypedDict, total=False):
    run_id: str
    tenant_id: int
    user_id: int
    agent_id: int | None
    conversation_id: int | None
    task_id: int | None
    user_input: str
    system_prompt: str | None
    history: list[HistoryItem]
    final_result: str
    execution_status: Literal["running", "completed"]
    error_message: str
