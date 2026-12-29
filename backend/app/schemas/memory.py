"""Public memory request contracts. Identity always comes from UserContext."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.memory.schemas import MemoryContent, MemoryReason, MemoryScore, MemoryType


class MemoryCreate(BaseModel):
    memory_type: MemoryType = MemoryType.SEMANTIC
    content: MemoryContent
    importance: MemoryScore = 0.5


class MemorySearch(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    memory_types: list[MemoryType] | None = Field(default=None, max_length=6)
    top_k: int = Field(default=5, ge=1, le=30)


class MemoryUpdate(BaseModel):
    content: MemoryContent
    reason: MemoryReason | None = None


class MemoryDuplicateQuery(BaseModel):
    memory_type: MemoryType = MemoryType.SEMANTIC
    content: MemoryContent
    top_k: int = Field(default=5, ge=1, le=30)
