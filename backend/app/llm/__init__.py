from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.db import session_factory
from app.llm.provider import (
    BudgetExceeded,
    DocumentPart,
    LLMError,
    LLMProvider,
    LLMRefusal,
    LLMRequest,
    LLMResult,
    TextPart,
)
from app.llm.service import LLMService


@lru_cache
def _provider() -> LLMProvider:
    s = get_settings()
    if s.llm_provider == "fake":
        from app.llm.fake import FakeProvider

        return FakeProvider()
    from app.llm.anthropic_provider import AnthropicProvider

    key = s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else None
    return AnthropicProvider(key, refusal_fallback=s.llm_refusal_fallback)


def get_llm() -> LLMService:
    """FastAPI dependency (overridden in tests)."""
    return LLMService(_provider(), session_factory(), get_settings())


__all__ = [
    "BudgetExceeded",
    "DocumentPart",
    "LLMError",
    "LLMRefusal",
    "LLMRequest",
    "LLMResult",
    "LLMService",
    "TextPart",
    "get_llm",
]
