import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def test_settings_read_environment_variables(monkeypatch):
    monkeypatch.setenv("APP_NAME", "Test Personal Agent")
    monkeypatch.setenv("DATABASE_POOL_SIZE", "7")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, https://example.com")

    config = Settings(_env_file=None)

    assert config.app_name == "Test Personal Agent"
    assert config.database_pool_size == 7
    assert config.cors_origin_list == [
        "http://localhost:5173",
        "https://example.com",
    ]


def test_settings_ignore_empty_cors_origins():
    config = Settings(_env_file=None, cors_origins=" , http://localhost:5173, ,")

    assert config.cors_origin_list == ["http://localhost:5173"]


def test_settings_reject_invalid_database_pool_size():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_pool_size=0)


def test_production_rejects_placeholder_signing_keys():
    with pytest.raises(ValidationError, match="secret_key"):
        Settings(_env_file=None, app_env="production")


def test_production_accepts_distinct_strong_signing_keys():
    config = Settings(
        _env_file=None,
        app_env="production",
        secret_key="production-secret-key-0123456789-ABC",
        jwt_secret_key="production-jwt-secret-9876543210-XYZ",
    )

    assert config.app_env == "production"


def test_get_settings_returns_cached_instance(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("APP_NAME", "Cached Settings Test")
    try:
        first = get_settings()
        second = get_settings()
        assert first is second
        assert first.app_name == "Cached Settings Test"
    finally:
        get_settings.cache_clear()
