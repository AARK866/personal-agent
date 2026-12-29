"""Bounded, optional OpenAI-compatible embeddings for the memory engine."""

import asyncio
import logging
import math
from numbers import Real

from langchain_openai import OpenAIEmbeddings

from app.core.config import Settings, settings
from app.memory.constants import MEMORY_VECTOR_DIMENSIONS

logger = logging.getLogger(__name__)


class InvalidEmbedding(ValueError):
    """The provider response cannot be stored or used for cosine search."""


def normalize_embedding(raw: object) -> list[float]:
    """Accept a finite, non-zero vector of the database dimension.

    Normalize before float32 storage (cosine distance is scale-invariant).
    Scaling the largest component first avoids overflow/underflow even if a
    compatible provider sends unusually large or small finite coordinates.
    """
    if not isinstance(raw, (list, tuple)) or len(raw) != MEMORY_VECTOR_DIMENSIONS:
        raise InvalidEmbedding("Unexpected embedding dimensions")
    if any(isinstance(value, bool) or not isinstance(value, Real) for value in raw):
        raise InvalidEmbedding("Embedding must contain real numbers")
    try:
        values = [float(value) for value in raw]
    except (OverflowError, TypeError, ValueError):
        raise InvalidEmbedding("Invalid embedding coordinates") from None
    if not all(math.isfinite(value) for value in values):
        raise InvalidEmbedding("Embedding must be finite")
    scale = max(map(abs, values))
    if scale == 0:
        raise InvalidEmbedding("Embedding must not be a zero vector")
    scaled = [value / scale for value in values]
    norm = math.sqrt(math.fsum(value * value for value in scaled))
    return [value / norm for value in scaled]


class EmbeddingAdapter:
    """Create the provider lazily and degrade to lexical-only memory on failure."""

    def __init__(self, config: Settings = settings, *, provider_factory=None):
        self.config = config
        self._provider_factory = provider_factory or OpenAIEmbeddings
        self._provider = None
        self._provider_config = None

    def _get_provider(self):
        config = self.config
        # Rebuild if the process configuration changes. Never log this tuple:
        # it contains the provider credential.
        key = (config.embedding_api_key, config.embedding_base_url,
               config.embedding_model, config.embedding_dimensions,
               config.embedding_timeout_seconds)
        if self._provider is None or self._provider_config != key:
            provider = self._provider_factory(
                model=config.embedding_model,
                api_key=config.embedding_api_key,
                base_url=config.embedding_base_url,
                dimensions=config.embedding_dimensions,
                timeout=config.embedding_timeout_seconds,
                max_retries=0,
                # Let the configured compatible endpoint tokenize input.
                # This avoids a local tokenizer download for custom models.
                check_embedding_ctx_length=False,
            )
            self._provider = provider
            self._provider_config = key
        return self._provider

    async def embed(self, text: str) -> list[float] | None:
        if not text.strip() or not self.config.embedding_api_key.strip():
            return None
        if self.config.embedding_dimensions != MEMORY_VECTOR_DIMENSIONS:
            logger.warning("Embedding configuration does not match the memory column; using lexical fallback")
            return None
        try:
            # Bound the whole async request, not just an individual SDK HTTP
            # timeout. External cancellation still propagates to the caller.
            async with asyncio.timeout(self.config.embedding_timeout_seconds):
                result = await self._get_provider().aembed_query(text)
            return normalize_embedding(result)
        except TimeoutError:
            logger.warning("Memory embedding timed out; using lexical fallback")
        except InvalidEmbedding:
            logger.warning("Memory embedding returned an invalid vector; using lexical fallback")
        except Exception:
            # Provider errors can contain authorization headers, request text or
            # response bodies. Never include raw exceptions in memory logs.
            logger.warning("Memory embedding provider unavailable; using lexical fallback")
        return None
