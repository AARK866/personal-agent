
def test_memory_type_contract():
    from app.memory.schemas import ExtractedMemory
    item = ExtractedMemory(memory_type="profile", content="岗位是研发工程师")
    assert item.importance == 0.5
