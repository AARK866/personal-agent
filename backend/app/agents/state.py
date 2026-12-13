from typing import TypedDict

class AgentState(TypedDict, total=False):
    tenant_id: int
    user_id: int
    conversation_id: int
    user_input: str
    system_prompt: str
    history: list[dict]
    final_result: str
    execution_status: str
    error_message: str
