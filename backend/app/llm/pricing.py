"""USD prices per 1M tokens, used to compute `llm_calls.cost_usd`.

Snapshot of Anthropic first-party list prices (2026-09), plus the OpenAI model used for web search
(2026-10, short-context rates). Override or extend at runtime with the
LLM_PRICES env var (JSON: {"model": {"input": x, "output": y, "cache_read": z}}).
Cache writes (5-minute TTL) are billed at 1.25x the input price.
"""

from __future__ import annotations

from app.llm.provider import Usage

PRICES: dict[str, dict[str, float]] = {
    "claude-fable-5-1": {"input": 10.0, "output": 50.0, "cache_read": 0.25},
    "claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.20},
    "claude-opus-5": {"input": 5.0, "output": 25.0, "cache_read": 0.50},
    "claude-opus-4-8": {"input": 5.0, "output": 25.0, "cache_read": 0.50},
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_read": 0.20},
    "claude-sonnet-5": {"input": 2.0, "output": 10.0, "cache_read": 0.20},
    "claude-haiku-4-5": {"input": 1.0, "output": 5.0, "cache_read": 0.10},
    "gpt-5.5": {"input": 5.0, "output": 30.0, "cache_read": 0.50},
}
CACHE_WRITE_MULTIPLIER = 1.25


def cost_usd(model: str, usage: Usage, overrides: dict[str, dict[str, float]] | None = None) -> float:
    table = {**PRICES, **(overrides or {})}
    p = table.get(model)
    if p is None:
        # Unknown model: price as the most expensive tier so budgets fail safe.
        p = max(table.values(), key=lambda x: x["output"])
    per = 1_000_000
    return round(
        usage.input_tokens * p["input"] / per
        + usage.output_tokens * p["output"] / per
        + usage.cache_read_tokens * p.get("cache_read", p["input"] * 0.1) / per
        + usage.cache_write_tokens * p["input"] * CACHE_WRITE_MULTIPLIER / per,
        6,
    )
