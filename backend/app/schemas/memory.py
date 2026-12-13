from typing import Literal
from pydantic import BaseModel, Field
class MemoryCreate(BaseModel):
    memory_type: Literal["profile", "preference", "semantic", "episodic", "task", "relationship"] = "semantic"
    content: str = Field(min_length=2, max_length=10000)
    importance: float = Field(default=0.5, ge=0, le=1)
class MemorySearch(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    memory_types: list[str] | None = None
    top_k: int = Field(default=5, ge=1, le=30)
class MemoryUpdate(BaseModel):
    content: str = Field(min_length=2, max_length=10000)
    reason: str | None = None
