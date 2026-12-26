"""Context assembly and bounded history compression.

Token counts are a deterministic approximation, not provider tokenizer results.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.agents.history_summary import (
    MAX_HISTORY_MESSAGES, RECENT_HISTORY_MESSAGES, SUMMARY_GUIDANCE, summarize_history,
)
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
    history_summary: str = ""
    summarized_history_messages: int = 0


def _remove_oldest_turn(items: list[dict[str, str]]) -> list[dict[str, str]]:
    count = 2 if (
        len(items) >= 2 and items[0]["role"] == "user"
        and items[1]["role"] == "assistant"
    ) else 1
    removed = items[:count]
    del items[:count]
    return removed


class ContextBuilder:
    def build(self, *, system_prompt: str | None, history, user_input: str,
              output_tokens: int | None = None) -> BuiltContext:
        # Reserve at least the configured default, and all of a larger
        # generation override. Never allow the requested output to eat the input.
        reserve = max(settings.llm_output_reserve_tokens, output_tokens or 0)
        budget = settings.llm_context_window_tokens - reserve
        if budget <= 0:
            raise ContextBudgetError("invalid_context_budget")

        prompt = prompt_manager.resolve(system_prompt)
        normalized = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if item.get("role") in {"user", "assistant"}
            and isinstance(item.get("content"), str)
        ]
        excluded = max(0, len(normalized) - MAX_HISTORY_MESSAGES)
        normalized = normalized[-MAX_HISTORY_MESSAGES:]
        recent = list(normalized)
        older: list[dict[str, str]] = []
        # Keep at most 20 full messages; prefer complete turns on the boundary.
        while len(recent) > RECENT_HISTORY_MESSAGES:
            older.extend(_remove_oldest_turn(recent))

        def measure(items, system=prompt, summary=""):
            return (
                estimate_tokens(system) + estimate_tokens(user_input)
                + sum(estimate_tokens(item["content"]) for item in items)
                + estimate_tokens(summary)
            )

        if measure([]) > budget:
            raise ContextBudgetError("prompt_and_current_input_exceed_budget")

        while recent and measure(recent) > budget:
            older.extend(_remove_oldest_turn(recent))

        # Reserve a bounded archive share when there are older messages,
        # while preserving at least the newest two full messages. If we cannot
        # create any excerpt, retain the ordinary recent-history result.
        guard_prompt = prompt + SUMMARY_GUIDANCE
        summary_target = min(settings.llm_history_summary_tokens,
                             (budget - measure([])) // 4)
        summary = None
        if older and summary_target > 0:
            candidate_recent = list(recent)
            candidate_older = list(older)
            remaining = budget - measure(candidate_recent, guard_prompt)
            while remaining < summary_target and len(candidate_recent) > 2:
                trial = list(candidate_recent)
                removed = _remove_oldest_turn(trial)
                if len(trial) < 2:
                    break
                candidate_recent = trial
                candidate_older.extend(removed)
                remaining = budget - measure(candidate_recent, guard_prompt)
            summary = summarize_history(
                candidate_older, budget=min(summary_target, remaining),
                measure=estimate_tokens,
            )
            if summary.text:
                recent, older = candidate_recent, candidate_older
                prompt = guard_prompt

        summary_text = summary.text if summary else ""
        return BuiltContext(
            system_prompt=prompt,
            history=tuple(recent),
            user_input=user_input,
            estimated_input_tokens=measure(recent, prompt, summary_text),
            input_token_budget=budget,
            # Counts full messages omitted, even if represented by an excerpt.
            dropped_history_messages=excluded + len(older),
            history_summary=summary_text,
            summarized_history_messages=summary.represented_messages if summary else 0,
        )


context_builder = ContextBuilder()
