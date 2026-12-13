from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV, env_file_encoding="utf-8", extra="ignore")
    app_name: str = "Personal Agent Platform"
    app_env: str = "local"
    secret_key: str = "change-this-secret-key-in-production"
    jwt_secret_key: str = "change-this-jwt-secret-key-in-production"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    database_url: str = "postgresql+asyncpg://app:change-me@localhost:5432/personal_agent"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "amqp://app:change-me@localhost:5672//"
    celery_result_backend: str = "redis://localhost:6379/1"
    llm_provider: str = "deepseek"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_temperature: float = 0.2
    llm_timeout_seconds: int = 90
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    default_tenant_code: str = "demo"
    default_admin_username: str = "admin"
    default_admin_password: str = "ChangeThis-Immediately!"
    default_admin_email: str = "admin@example.com"

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

settings = Settings()
