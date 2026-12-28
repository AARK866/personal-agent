"""Shared memory domain types for manual writes and model extraction."""

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


class MemoryType(str, Enum):
    PROFILE = "profile"
    PREFERENCE = "preference"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    TASK = "task"
    RELATIONSHIP = "relationship"


MemoryContent = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=10000)]
MemoryScore = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
MemoryReason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)]


class ExtractedMemory(BaseModel):
    memory_type: MemoryType
    content: MemoryContent
    importance: MemoryScore = 0.5
    confidence: MemoryScore = 0.8
