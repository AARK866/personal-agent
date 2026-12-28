import pytest
from pydantic import ValidationError

from app.memory.schemas import ExtractedMemory, MemoryType
from app.schemas.memory import MemoryCreate, MemorySearch, MemoryUpdate


def test_memory_type_contract():
    item = ExtractedMemory(memory_type="profile", content="岗位是研发工程师")
    assert item.importance == 0.5


@pytest.mark.parametrize("kind", list(MemoryType))
def test_day13_all_memory_kinds_share_contract(kind):
    assert MemoryCreate(memory_type=kind.value, content="  some fact  ").content == "some fact"
    assert MemorySearch(query="fact", memory_types=[kind.value]).memory_types == [kind]
    assert ExtractedMemory(memory_type=kind.value, content="some fact").memory_type == kind


@pytest.mark.parametrize("kwargs", [
    {"memory_type": "unknown", "content": "valid"},
    {"content": "  "},
    {"content": " a "},
    {"content": "x" * 10001},
    {"content": "valid", "importance": -0.01},
    {"content": "valid", "importance": 1.01},
    {"content": "valid", "importance": float("nan")},
    {"content": "valid", "importance": float("inf")},
])
def test_day13_invalid_memory_create(kwargs):
    with pytest.raises(ValidationError):
        MemoryCreate(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {"query": "   "},
    {"query": "x" * 2001},
    {"query": "ok", "memory_types": ["unknown"]},
    {"query": "ok", "top_k": 0},
    {"query": "ok", "top_k": 31},
])
def test_day13_invalid_search(kwargs):
    with pytest.raises(ValidationError):
        MemorySearch(**kwargs)


def test_day13_update_reason_and_confidence_are_bounded():
    assert MemoryUpdate(content="  new content ", reason=" changed ").model_dump() == {
        "content": "new content", "reason": "changed",
    }
    with pytest.raises(ValidationError):
        MemoryUpdate(content="valid", reason="x" * 257)
    with pytest.raises(ValidationError):
        ExtractedMemory(memory_type="task", content="valid", confidence=2)
