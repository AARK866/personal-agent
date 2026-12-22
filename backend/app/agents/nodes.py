from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_openai import ChatOpenAI
from app.core.config import settings
from app.agents.state import AgentState

def build_chat_model():
    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY 未配置，请在 .env 中配置模型 API Key")
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
        streaming=True,
    )

def text_content(content) -> str:
    """Extract assistant text, never stringify tool/reasoning/metadata blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block if isinstance(block, str) else block["text"]
            for block in content
            if isinstance(block, str) or (isinstance(block, dict)
                and block.get("type") == "text" and isinstance(block.get("text"), str))
        )
    return ""


async def response_node(state: AgentState):
    model = build_chat_model()
    system_prompt = state.get("system_prompt") or (
        "你是一个可靠的个人智能助理。回答要准确、清晰、可执行；"
        "如果信息不足，明确说明假设并提出必要问题。"
    )
    messages = [SystemMessage(content=system_prompt)]
    for item in state.get("history", [])[-20:]:
        role, content = item.get("role"), item.get("content", "")
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))
    messages.append(HumanMessage(content=state["user_input"]))
    result = await model.ainvoke(messages)
    return {"final_result": text_content(result.content), "execution_status": "completed"}
