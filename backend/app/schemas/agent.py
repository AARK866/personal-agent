from pydantic import BaseModel, Field

class AgentCreate(BaseModel):
    agent_code: str = Field(min_length=2, max_length=64)
    agent_name: str = Field(min_length=2, max_length=128)
    agent_type: str = "personal"
    description: str | None = None
    system_prompt: str | None = None
    runtime_config: dict = Field(default_factory=dict)

class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    enable_memory: bool = True
    enable_multi_agent: bool = True
