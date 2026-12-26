from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from app.agents.context import context_builder
from app.agents.model_manager import ModelOverrides, model_manager
from app.agents.state import AgentState


def build_chat_model(model_config: dict | None = None):
    return model_manager.build(model_config, streaming=True)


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
    overrides = ModelOverrides.model_validate(state.get("model_overrides") or {})
    context = context_builder.build(
        system_prompt=state.get("system_prompt"),
        history=state.get("history", []),
        user_input=state["user_input"],
        output_tokens=overrides.max_tokens,
    )
    model = build_chat_model(state.get("model_overrides"))
    messages = [SystemMessage(content=context.system_prompt)]
    if context.history_summary:
        messages.append(HumanMessage(content=context.history_summary))
    for item in context.history:
        if item["role"] == "user":
            messages.append(HumanMessage(content=item["content"]))
        elif item["role"] == "assistant":
            messages.append(AIMessage(content=item["content"]))
    messages.append(HumanMessage(content=context.user_input))
    result = await model.ainvoke(messages)
    return {
        "final_result": text_content(result.content),
        "execution_status": "completed",
        "context_usage": {
            "estimated_input_tokens": context.estimated_input_tokens,
            "input_token_budget": context.input_token_budget,
            "dropped_history_messages": context.dropped_history_messages,
            "summarized_history_messages": context.summarized_history_messages,
        },
    }
