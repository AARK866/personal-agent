"""Provider, numerical and retrieval contracts without external API calls."""

import asyncio
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.core.config import Settings
from app.memory.constants import MEMORY_VECTOR_DIMENSIONS
from app.memory.embedding import EmbeddingAdapter, InvalidEmbedding, normalize_embedding
from app.memory.repository import MemoryRepository
from app.memory.retrieval import fuse_candidates
from app.memory.service import MemoryService
from app.models.memory import Memory


def vector(first=1.0, second=0.0):
    return [first, second] + [0.0] * (MEMORY_VECTOR_DIMENSIONS - 2)


def config(**overrides):
    values = {
        "embedding_api_key": "test-key-not-real",
        "embedding_base_url": "https://embedding.invalid/v1",
        "embedding_model": "test-embedding",
        "embedding_dimensions": MEMORY_VECTOR_DIMENSIONS,
        "embedding_timeout_seconds": 0.15,
    }
    return Settings(_env_file=None, **(values | overrides))


@pytest.mark.parametrize("size", [1.0, 1e300, 1e-300])
def test_day14_vector_normalizes_without_overflow_or_underflow(size):
    result = normalize_embedding(vector(size, -size))
    assert len(result) == MEMORY_VECTOR_DIMENSIONS
    assert result[:2] == pytest.approx([math.sqrt(0.5), -math.sqrt(0.5)])
    assert math.fsum(x*x for x in result) == pytest.approx(1.0)
    assert Memory.__table__.c.embedding.type.dim == MEMORY_VECTOR_DIMENSIONS


@pytest.mark.parametrize("raw", [
    None, {}, [1], [1] * 1537, vector(0), vector(float("nan")),
    vector(float("inf")), vector(float("-inf")), vector(True),
    vector("1"), vector(10 ** 1000), vector(complex(1, 1)),
])
def test_day14_rejects_malformed_vectors(raw):
    with pytest.raises(InvalidEmbedding):
        normalize_embedding(raw)


@pytest.mark.parametrize("timeout", [0, -1, 121, float("nan"), float("inf")])
def test_day14_embedding_timeout_configuration(timeout):
    with pytest.raises(ValidationError):
        config(embedding_timeout_seconds=timeout)


@pytest.mark.asyncio
@pytest.mark.parametrize("overrides,text", [
    ({"embedding_api_key": ""}, "a fact"),
    ({"embedding_api_key": "  "}, "a fact"),
    ({"embedding_dimensions": 768}, "a fact"),
    ({}, "   "),
])
async def test_day14_disabled_or_mismatched_embedding_never_calls_provider(overrides, text):
    factory = Mock()
    adapter = EmbeddingAdapter(config(**overrides), provider_factory=factory)
    assert await adapter.embed(text) is None
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_day14_lazy_provider_reuse_and_configuration_change():
    factory = Mock(side_effect=lambda **_: SimpleNamespace(aembed_query=AsyncMock(return_value=vector(3, 4))))
    settings = config()
    adapter = EmbeddingAdapter(settings, provider_factory=factory)
    assert (await adapter.embed("first"))[:2] == pytest.approx([0.6, 0.8])
    assert await adapter.embed("second") is not None
    factory.assert_called_once_with(
        model="test-embedding", api_key="test-key-not-real",
        base_url="https://embedding.invalid/v1", dimensions=1536,
        timeout=0.15, max_retries=0, check_embedding_ctx_length=False,
    )
    settings.embedding_model = "another-model"
    assert await adapter.embed("third") is not None
    assert factory.call_count == 2
    assert factory.call_args.kwargs["model"] == "another-model"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["constructor", "request", "wrong-size", "timeout"])
async def test_day14_provider_errors_degrade_without_logging_sensitive_text(mode, caplog):
    marker = "PRIVATE-PROVIDER-RESPONSE"
    async def request(_):
        if mode == "request":
            raise RuntimeError(marker)
        if mode == "timeout":
            await asyncio.sleep(2)
        return [1.0]

    def factory(**_):
        if mode == "constructor":
            raise ValueError(marker)
        return SimpleNamespace(aembed_query=request)

    adapter = EmbeddingAdapter(config(embedding_timeout_seconds=0.02), provider_factory=factory)
    assert await asyncio.wait_for(adapter.embed("PRIVATE-MEMORY-TEXT"), timeout=0.5) is None
    assert "fallback" in caplog.text
    assert marker not in caplog.text and "PRIVATE-MEMORY-TEXT" not in caplog.text
    assert "test-key-not-real" not in caplog.text


@pytest.mark.asyncio
async def test_day14_cancelled_embedding_is_not_swallowed():
    started = asyncio.Event()

    async def request(_):
        started.set()
        await asyncio.sleep(5)

    adapter = EmbeddingAdapter(config(), provider_factory=lambda **_: SimpleNamespace(aembed_query=request))
    task = asyncio.create_task(adapter.embed("test"))
    await asyncio.wait_for(started.wait(), timeout=0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_day14_real_sdk_request_via_mock_http_transport():
    # Exercise the installed LangChain/OpenAI client without a network request.
    import json
    from langchain_openai import OpenAIEmbeddings
    from openai import _base_client

    # Use the HTTP client implementation selected by the installed SDK.
    # Some distributions use httpx2; standard SDKs use httpx.
    sdk_http = getattr(_base_client, "httpx2", httpx)
    calls = []
    async def handler(request):
        calls.append(request)
        assert request.url.path == "/v1/embeddings"
        body = json.loads(request.content)
        assert body["model"] == "test-embedding"
        assert body["dimensions"] == MEMORY_VECTOR_DIMENSIONS
        assert request.headers["Authorization"] == "Bearer test-key-not-real"
        assert body["input"] in ("文字", ["文字"])
        return sdk_http.Response(200, json={
            "object": "list", "model": "test-embedding",
            "data": [{"object": "embedding", "index": 0, "embedding": vector(3, 4)}],
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        })

    def forbid_sync_request(_):
        raise AssertionError("Embedding adapter must use the asynchronous SDK")

    with sdk_http.Client(transport=sdk_http.MockTransport(forbid_sync_request), trust_env=False) as sync_client:
        async with sdk_http.AsyncClient(transport=sdk_http.MockTransport(handler), trust_env=False) as client:
            adapter = EmbeddingAdapter(config(embedding_timeout_seconds=2),
                                       provider_factory=lambda **kwargs: OpenAIEmbeddings(
                                           **kwargs, http_client=sync_client, http_async_client=client))
            result = await adapter.embed("文字")
    assert result is not None
    assert result[:2] == pytest.approx([0.6, 0.8])
    assert len(calls) == 1


def test_day14_postgresql_cosine_query_keeps_scope_type_and_index_order():
    base = MemoryRepository.active_query(41, 72).where(Memory.memory_type.in_(["profile"]))
    stmt = MemoryRepository.vector_statement(base, vector(), 15)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "memories.tenant_id =" in sql
    assert "memories.user_id =" in sql
    assert "memories.status =" in sql
    assert "memories.memory_type IN" in sql
    assert "memories.embedding IS NOT NULL" in sql
    assert "ORDER BY memories.embedding <=>" in sql
    assert "LIMIT" in sql
    assert 41 in compiled.params.values() and 72 in compiled.params.values()
    assert "active" in compiled.params.values() and ["profile"] in compiled.params.values()
    assert 15 in compiled.params.values()


@pytest.mark.asyncio
async def test_day14_nonfinite_legacy_distances_are_ignored():
    rows = [(SimpleNamespace(id=1), 0.15), (SimpleNamespace(id=2), float("nan")),
            (SimpleNamespace(id=3), None), (SimpleNamespace(id=4), float("inf"))]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: rows)))
    items = await MemoryRepository.vector_candidates(db, MemoryRepository.active_query(1, 2), vector(), 5)
    assert [item.id for item in items] == [1]


def test_day14_hybrid_fusion_boosts_overlap_and_deduplicates():
    a, b, c = [SimpleNamespace(id=i) for i in (1, 2, 3)]
    assert [x.id for x in fuse_candidates([a, b, b], [c, b], 3)] == [2, 3, 1]
    assert [x.id for x in fuse_candidates([a, b], [], 1)] == [1]
    assert fuse_candidates([], [], 3) == []


@pytest.mark.asyncio
async def test_day14_search_validation_and_empty_query_do_not_access_db():
    adapter = SimpleNamespace(embed=AsyncMock())
    service = MemoryService(embedding=adapter)
    db = Mock()
    assert await service.search(db, 1, 2, "  ") == []
    with pytest.raises(ValueError):
        await service.search(db, 1, 2, "text", top_k=31)
    adapter.embed.assert_not_awaited()
    assert not db.mock_calls


@pytest.mark.asyncio
async def test_day14_service_combines_vector_only_and_lexical_candidates(monkeypatch):
    from contextlib import asynccontextmanager

    a, b, c = [SimpleNamespace(id=i) for i in (1, 2, 3)]
    entered = []

    @asynccontextmanager
    async def savepoint():
        entered.append("begin")
        yield
        entered.append("end")

    db = SimpleNamespace(begin_nested=savepoint)
    adapter = SimpleNamespace(embed=AsyncMock(return_value=vector()))
    lexical = AsyncMock(return_value=[a, b])
    semantic = AsyncMock(return_value=[c, b])
    monkeypatch.setattr(MemoryRepository, "lexical_candidates", lexical)
    monkeypatch.setattr(MemoryRepository, "vector_candidates", semantic)
    result = await MemoryService(embedding=adapter).search(
        db, 12, 34, " search text ", ["profile"], top_k=2)
    assert [row.id for row in result] == [2, 3]
    assert entered == ["begin", "end"]
    adapter.embed.assert_awaited_once_with("search text")
    lexical_db, lexical_base, query, limit = lexical.call_args.args
    semantic_db, semantic_base, embedding, semantic_limit = semantic.call_args.args
    assert lexical_db is semantic_db is db
    assert lexical_base is semantic_base
    assert query == "search text" and limit == semantic_limit == 6
    assert embedding == vector()
    compiled = lexical_base.compile(dialect=postgresql.dialect())
    assert 12 in compiled.params.values() and 34 in compiled.params.values()
    assert "active" in compiled.params.values() and ["profile"] in compiled.params.values()
