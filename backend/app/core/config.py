"""Application settings loaded from environment variables and the project .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """Centralized, validated configuration for the API and background workers."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        validate_default=True,
    )

    app_name: str = Field(default="Personal Agent Platform", min_length=1)
    app_env: str = Field(default="local", min_length=1)
    secret_key: str = "change-this-secret-key-in-production"
    jwt_secret_key: str = "change-this-jwt-secret-key-in-production"
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_minutes: int = Field(default=60, gt=0)

    database_url: str = "postgresql+asyncpg://app:change-me@localhost:5432/personal_agent"
    database_echo: bool = False
    database_pool_size: int = Field(default=10, ge=1)
    database_max_overflow: int = Field(default=20, ge=0)
    database_pool_recycle_seconds: int = Field(default=1800, gt=0)
    database_pool_timeout_seconds: int = Field(default=30, gt=0)

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "amqp://app:change-me@localhost:5672//"
    celery_result_backend: str = "redis://localhost:6379/1"

    llm_provider: str = "deepseek"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    llm_timeout_seconds: int = Field(default=90, gt=0)
    agent_execution_timeout_seconds: int = Field(default=120, gt=0, le=3600)
    chat_memory_timeout_seconds: int = Field(default=15, gt=0, le=120)
    llm_context_window_tokens: int = Field(default=8192, ge=1024)
    llm_output_reserve_tokens: int = Field(default=1024, ge=128)
    llm_history_summary_tokens: int = Field(default=512, ge=0, le=4096)

    memory_extraction_enabled: bool = True
    memory_extraction_timeout_seconds: float = Field(default=8.0, gt=0, le=120, allow_inf_nan=False)
    memory_extraction_min_importance: float = Field(default=0.4, ge=0, le=1, allow_inf_nan=False)
    memory_extraction_min_confidence: float = Field(default=0.7, ge=0, le=1, allow_inf_nan=False)
    memory_duplicate_similarity_threshold: float = Field(default=0.9, ge=0.5, le=1, allow_inf_nan=False)

    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = Field(default=1536, gt=0)
    embedding_timeout_seconds: float = Field(default=8.0, gt=0, le=120, allow_inf_nan=False)
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"

    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    default_tenant_code: str = "demo"
    default_admin_username: str = "admin"
    default_admin_password: str = "ChangeThis-Immediately!"
    default_admin_email: str = "admin@example.com"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return normalized origins for FastAPI's CORS middleware."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        """Reject known placeholder or weak signing keys in production."""
        if self.app_env.strip().lower() not in {"prod", "production"}:
            return self

        placeholders = ("change-this", "replace-with", "your-secret", "changeme")
        for field_name in ("secret_key", "jwt_secret_key"):
            value = getattr(self, field_name).strip()
            if len(value) < 32 or any(marker in value.lower() for marker in placeholders):
                raise ValueError(
                    f"{field_name} must contain at least 32 non-placeholder characters in production"
                )

        if self.secret_key == self.jwt_secret_key:
            raise ValueError("secret_key and jwt_secret_key must be different in production")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return one Settings instance per process."""
    return Settings()


# Keep the existing import style stable across the application:
# `from app.core.config import settings`.
settings = get_settings()
