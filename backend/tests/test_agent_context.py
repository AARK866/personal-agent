import pytest
from pydantic import ValidationError

from app.agents.context import ContextBudgetError, ContextBuilder, estimate_tokens
from app.agents.model_manager import ModelManager, ModelOverrides
from app.core.config import settings


def test_token_estimator_counts_cjk_and_ascii_conservatively():
    assert estimate_tokens("你好") == 2
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("") == 0


def test_context_builder_keeps_recent_history_and_reports_dropped_messages(monkeypatch):
    monkeypatch.setattr(settings, "llm_context_window_tokens", 1024)
    monkeypatch.setattr(settings, "llm_output_reserve_tokens", 969)
    history = [
        {"role": "user", "content": "old " + ("x" * 160)},
        {"role": "assistant", "content": "old answer " + ("y" * 160)},
        {"role": "user", "content": "recent question"},
        {"role": "assistant", "content": "recent answer"},
        {"role": "system", "content": "must be ignored"},
    ]

    result = ContextBuilder().build(
        system_prompt="system prompt", history=history, user_input="current question"
    )

    assert result.history == tuple(history[2:4])
    assert result.dropped_history_messages == 2
    assert result.estimated_input_tokens <= result.input_token_budget
    assert result.user_input == "current question"


def test_context_builder_never_drops_current_input_or_system_prompt(monkeypatch):
    monkeypatch.setattr(settings, "llm_context_window_tokens", 1024)
    monkeypatch.setattr(settings, "llm_output_reserve_tokens", 1000)

    with pytest.raises(ContextBudgetError, match="exceed_budget"):
        ContextBuilder().build(
            system_prompt="system " * 30, history=[], user_input="question " * 30
        )


def test_context_builder_uses_default_prompt():
    result = ContextBuilder().build(system_prompt=None, history=[], user_input="hello")
    assert "个人智能助理" in result.system_prompt


def test_model_overrides_allow_only_model_temperature_and_max_tokens():
    result = ModelOverrides.model_validate({
        "model": "model-x", "temperature": 0.4, "max_tokens": 2048
    })
    assert result.model == "model-x"
    assert result.temperature == 0.4
    assert result.max_tokens == 2048


@pytest.mark.parametrize("value", [
    {"api_key": "attacker-key"},
    {"base_url": "https://attacker.example"},
    {"temperature": 3},
    {"max_tokens": 0},
    {"model": ""},
])
def test_model_overrides_reject_unsafe_or_invalid_fields(value):
    with pytest.raises(ValidationError):
        ModelOverrides.model_validate(value)


def test_model_manager_uses_global_credentials_and_agent_overrides(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "global-secret")
    monkeypatch.setattr(settings, "llm_model", "default-model")
    monkeypatch.setattr(settings, "llm_temperature", 0.2)
    monkeypatch.setattr(settings, "llm_timeout_seconds", 45)
    monkeypatch.setattr(settings, "llm_base_url", "https://provider.example/v1")

    config = ModelManager().resolve({"model": "agent-model", "temperature": 0.7})

    assert config.model == "agent-model"
    assert config.temperature == 0.7
    assert config.api_key == "global-secret"
    assert config.base_url == "https://provider.example/v1"
    assert config.timeout == 45


def test_model_manager_rejects_missing_global_api_key(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        ModelManager().resolve({})
