"""Centralized model configuration and construction."""
from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import settings


class ModelOverrides(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(default=None, min_length=1, max_length=128)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)


@dataclass(frozen=True)
class ResolvedModelConfig:
    model: str
    temperature: float
    max_tokens: int
    timeout: int
    provider: str
    base_url: str | None
    api_key: str = field(repr=False)


class ModelManager:
    """Resolve only safe per-agent knobs; credentials/provider URLs stay global."""

    def resolve(self, overrides: dict | None = None) -> ResolvedModelConfig:
        try:
            values = ModelOverrides.model_validate(overrides or {})
        except ValidationError as exc:
            raise ValueError("Invalid agent model configuration") from None
        if not settings.llm_api_key:
            raise RuntimeError("LLM_API_KEY is not configured")
        return ResolvedModelConfig(
            model=values.model or settings.llm_model,
            temperature=(values.temperature if values.temperature is not None
                         else settings.llm_temperature),
            max_tokens=values.max_tokens or settings.llm_output_reserve_tokens,
            timeout=settings.llm_timeout_seconds,
            provider=settings.llm_provider,
            base_url=settings.llm_base_url or None,
            api_key=settings.llm_api_key,
        )

    def build(self, overrides: dict | None = None, *, streaming: bool = True):
        config = self.resolve(overrides)
        from langchain_openai import ChatOpenAI
        kwargs = {
            "model": config.model,
            "api_key": config.api_key,
            "base_url": config.base_url,
            "temperature": config.temperature,
            "timeout": config.timeout,
            "max_retries": 2,
            "streaming": streaming,
        }
        kwargs["max_tokens"] = config.max_tokens
        return ChatOpenAI(**kwargs)


model_manager = ModelManager()
