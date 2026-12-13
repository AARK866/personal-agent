from functools import lru_cache
from langgraph.graph import StateGraph, START, END
from app.agents.state import AgentState
from app.agents.nodes import response_node

@lru_cache(maxsize=1)
def _compile_graph():
    builder = StateGraph(AgentState)
    builder.add_node("response", response_node)
    builder.add_edge(START, "response")
    builder.add_edge("response", END)
    return builder.compile()

async def get_agent_graph():
    return _compile_graph()
