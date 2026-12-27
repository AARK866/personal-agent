"""Context assembly and deterministic budget enforcement.

The estimator is intentionally dependency-free. It counts CJK characters
individually and groups other text at four characters per estimated token.
It is a planning estimate, not a provider tokenizer guarantee.
"""
from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass

from app.agents.prompts import prompt_manager
from app.core.config import settings


class ContextBudgetError(ValueError):
    """The system prompt and current user input cannot fit the configured budget."""


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = 0
    other = 0
    for char in text:
        code = ord(char)
        if (0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF
                or 0xF900 <= code <= 0xFAFF or 0x3040 <= code <= 0x30FF
                or 0xAC00 <= code <= 0xD7AF):
            cjk += 1
        else:
            other += 1
    return cjk + math.ceil(other / 4)


@dataclass(frozen=True)
class BuiltContext:
    system_prompt: str
    history: tuple[dict[str, str], ...]
    user_input: str
    estimated_input_tokens: int
    input_token_budget: int
    dropped_history_messages: int


class ContextBuilder:
    def build(self, *, system_prompt: str | None, history, user_input: str) -> BuiltContext:
        total_window = settings.llm_context_window_tokens
        reserve = settings.llm_output_reserve_tokens
        budget = total_window - reserve
        if budget <= 0:
            raise ContextBudgetError("invalid_context_budget")

        prompt = prompt_manager.resolve(system_prompt)
        normalized = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if item.get("role") in {"user", "assistant"}
            and isinstance(item.get("content"), str)
        ]

        def measure(items):
            return (estimate_tokens(prompt) + estimate_tokens(user_input)
                    + sum(estimate_tokens(item["content"]) for item in items))

        required = measure([])
        if required > budget:
            raise ContextBudgetError("prompt_and_current_input_exceed_budget")

        dropped = 0
        while normalized and measure(normalized) > budget:
            # Prefer removing a complete oldest user/assistant turn so the
            # prompt does not retain an orphaned assistant response.
            remove_count = 2 if (
                len(normalized) >= 2
                and normalized[0]["role"] == "user"
                and normalized[1]["role"] == "assistant"
            ) else 1
            del normalized[:remove_count]
            dropped += remove_count

        return BuiltContext(
            system_prompt=prompt,
            history=tuple(normalized),
            user_input=user_input,
            estimated_input_tokens=measure(normalized),
            input_token_budget=budget,
            dropped_history_messages=dropped,
        )


context_builder = ContextBuilder()
