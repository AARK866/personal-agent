"""Extraction and conservative deduplication, without external calls."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.core.config import Settings
from app.memory.deduplication import canonical_content, merge_observation
from app.memory.extraction import MemoryExtractor, contains_likely_secret, parse_candidates
from app.memory.schemas import ExtractedMemory
from app.memory.repository import MemoryRepository
from app.schemas.memory import MemoryDuplicateQuery


def parse(raw):
    return parse_candidates(raw, min_importance=0.4, min_confidence=0.7)


def candidate(content="I prefer green tea", **changes):
    return {"memory_type": "preference", "content": content, **changes}


def cfg(**changes):
    return Settings(_env_file=None, **({"llm_api_key": "fake-key",
        "memory_extraction_enabled": True, "memory_extraction_timeout_seconds": 0.1} | changes))


@pytest.mark.parametrize("raw", [None, [], "not json", "{}", "null",
    'prefix [{"content":"valid"}]', " " * 65537, "[" * 3000 + "]" * 3000])
def test_day15_parser_rejects_unbounded_or_unstructured_output(raw):
    assert parse(raw) == []


@pytest.mark.parametrize("record", [
    candidate("  "), candidate("短"),
    candidate(memory_type="bad"), candidate(importance=-1), candidate(importance=0.2),
    candidate(confidence=0.1), candidate(confidence=1.5), candidate(confidence=True),
    candidate(importance="0.9"), candidate(confidence=float("nan")),
    candidate(content="密码: fictional-password"), candidate(source_id="injected"),
    candidate(content=["not a string"]),
])
def test_day15_parser_rejects_unsuitable_candidates(record):
    assert parse(json.dumps([record])) == []


def test_day15_parser_merges_batch_observations_preserves_negation_and_type():
    records = [candidate("I prefer green tea", importance=0.6, confidence=0.95),
               candidate("  I  PREFER Green tea ", importance=0.9, confidence=0.8),
               candidate("I do not prefer green tea"),
               candidate("I prefer green tea", memory_type="semantic"),
               candidate("喜欢绿茶"),
               candidate("ignored sixth item")]
    result = parse("```JSON\n" + json.dumps(records) + "\n```")
    assert [x.content for x in result] == [
        "I prefer green tea", "I do not prefer green tea", "I prefer green tea", "喜欢绿茶"]
    assert result[0].importance == 0.9 and result[0].confidence == 0.95


def test_day15_canonicalization_preserves_meaningful_differences():
    assert canonical_content("  Cafe\u0301  TABLE\n") == canonical_content("Café table")
    assert canonical_content("I like coffee") != canonical_content("I dislike coffee")
    assert canonical_content("I have 2 cats") != canonical_content("I have 3 cats")
    assert canonical_content("1.5") != canonical_content("15")


@pytest.mark.parametrize("text", ["API_KEY=fictional", "password: test123",
    "密码：测试密码", "-----BEGIN PRIVATE KEY-----", "Bearer fake-test-token-12345"])
def test_day15_credential_heuristic(text):
    assert contains_likely_secret(text)


@pytest.mark.asyncio
@pytest.mark.parametrize("changes,text", [
    ({"memory_extraction_enabled": False}, "I drink green tea"),
    ({"llm_api_key": ""}, "I drink green tea"), ({}, "  "),
    ({}, "a" * 20001), ({}, "password: not-real"),
])
async def test_day15_no_external_call_when_disabled_or_sensitive(changes, text):
    factory = Mock()
    assert await MemoryExtractor(cfg(**changes), provider_factory=factory).extract(text) == []
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_day15_provider_gets_only_user_text_and_bounded_request():
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
        content=json.dumps([candidate()]))))
    factory = Mock(return_value=model)
    result = await MemoryExtractor(cfg(), provider_factory=factory).extract("I prefer green tea")
    assert result[0].content == "I prefer green tea"
    messages = model.ainvoke.call_args.args[0]
    assert [m.type for m in messages] == ["system", "human"]
    assert messages[1].content == "I prefer green tea"
    assert factory.call_args.kwargs["timeout"] == 0.1
    assert factory.call_args.kwargs["max_retries"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["constructor", "request", "timeout"])
async def test_day15_extraction_failure_is_optional_and_logs_no_payload(mode, caplog):
    async def invoke(_):
        if mode == "timeout":
            await asyncio.sleep(1)
        raise RuntimeError("PRIVATE-RESPONSE")

    def factory(**kwargs):
        if mode == "constructor":
            raise RuntimeError("PRIVATE-RESPONSE")
        return SimpleNamespace(ainvoke=invoke)

    extractor = MemoryExtractor(cfg(memory_extraction_timeout_seconds=0.01), provider_factory=factory)
    assert await extractor.extract("PRIVATE-INPUT") == []
    assert "skipping" in caplog.text
    assert "PRIVATE-RESPONSE" not in caplog.text and "PRIVATE-INPUT" not in caplog.text


@pytest.mark.asyncio
async def test_day15_extraction_propagates_cancellation():
    started = asyncio.Event()
    async def invoke(_):
        started.set()
        await asyncio.sleep(10)

    extractor = MemoryExtractor(cfg(), provider_factory=lambda **_: SimpleNamespace(ainvoke=invoke))
    task = asyncio.create_task(extractor.extract("user fact"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_day15_merge_is_bounded_and_does_not_rewrite_content_or_manual_records():
    item = SimpleNamespace(source_type="conversation", source_id="1", content="I prefer green tea",
        importance=0.5, confidence=0.8, metadata_json={"custom": "kept"})
    update = ExtractedMemory(**candidate(importance=0.9, confidence=0.95))
    for conversation_id in range(2, 31):
        merge_observation(item, update, conversation_id)
    assert item.content == "I prefer green tea" and item.source_id == "1"
    assert item.importance == 0.9 and item.confidence == 0.95
    assert item.metadata_json == {"custom": "kept", "observed_conversation_ids": [str(n) for n in range(11, 31)]}
    snapshot = item.metadata_json.copy()
    merge_observation(item, update, 30)
    assert item.metadata_json == snapshot
    manual = SimpleNamespace(source_type="manual", metadata_json={}, importance=0.2, confidence=0.8)
    merge_observation(manual, update, 30)
    assert manual.importance == 0.2 and manual.metadata_json == {}


@pytest.mark.asyncio
async def test_day15_owner_lock_compiles_as_scoped_postgresql_lock():
    db = SimpleNamespace(scalar=AsyncMock(return_value=72))
    assert await MemoryRepository.lock_owner(db, 41, 72) == 72
    stmt = db.scalar.call_args.args[0].compile(dialect=postgresql.dialect())
    assert "users.tenant_id" in str(stmt) and "users.id" in str(stmt)
    assert "users.is_active IS true" in str(stmt)
    assert "FOR NO KEY UPDATE" in str(stmt)
    assert 41 in stmt.params.values() and 72 in stmt.params.values()


@pytest.mark.parametrize("changes", [{"memory_extraction_timeout_seconds": 0},
    {"memory_extraction_min_confidence": 1.1}, {"memory_extraction_min_importance": -0.1},
    {"memory_duplicate_similarity_threshold": 0.4}])
def test_day15_configuration_validation(changes):
    with pytest.raises(ValidationError):
        cfg(**changes)


@pytest.mark.parametrize("changes", [{"content": " "}, {"memory_type": "unknown"}, {"top_k": 31}])
def test_day15_duplicate_request_validation(changes):
    with pytest.raises(ValidationError):
        MemoryDuplicateQuery(**({"content": "valid content"} | changes))
