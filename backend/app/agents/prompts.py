"""System prompt defaults and safe prompt composition."""
from __future__ import annotations

DEFAULT_SYSTEM_PROMPT = (
    "你是一个可靠的个人智能助理。回答要准确、清晰、可执行；"
    "如果信息不足，明确说明假设并提出必要问题。"
)


class PromptManager:
    """Centralizes fallback prompt selection without changing tenant prompts."""

    @staticmethod
    def resolve(system_prompt: str | None) -> str:
        prompt = (system_prompt or "").strip()
        return prompt or DEFAULT_SYSTEM_PROMPT


prompt_manager = PromptManager()
