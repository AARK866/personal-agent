
from enum import Enum
from pydantic import BaseModel, Field

class MemoryType(str, Enum):
    PROFILE = "profile"
    PREFERENCE = "preference"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    TASK = "task"
    RELATIONSHIP = "relationship"

class ExtractedMemory(BaseModel):
    memory_type: MemoryType
    content: str = Field(min_length=1, max_length=10000)
    importance: float = Field(default=0.5, ge=0, le=1)
    confidence: float = Field(default=0.8, ge=0, le=1)
