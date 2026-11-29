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
from app.llm.web_search import WebSearchProvider, WebSearchUnavailable


@lru_cache
def _provider() -> LLMProvider:
    s = get_settings()
    if s.llm_provider == "fake":
        from app.llm.fake import FakeProvider

        return FakeProvider()
    from app.llm.anthropic_provider import AnthropicProvider

    key = s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else None
    return AnthropicProvider(key, refusal_fallback=s.llm_refusal_fallback)


@lru_cache
def web_search_provider() -> WebSearchProvider | None:
    """OpenAI's web search when OPENAI_API_KEY is set, else none (tests inject FakeWebSearch)."""
    s = get_settings()
    if s.openai_api_key is None or not s.openai_api_key.get_secret_value():
        return None
    from app.llm.openai_search import OpenAIWebSearch

    return OpenAIWebSearch(s.openai_api_key.get_secret_value())


def get_llm() -> LLMService:
    """FastAPI dependency (overridden in tests)."""
    return LLMService(_provider(), session_factory(), get_settings(), web_search=web_search_provider())


__all__ = [
    "BudgetExceeded",
    "DocumentPart",
    "LLMError",
    "LLMRefusal",
    "LLMRequest",
    "LLMResult",
    "LLMService",
    "TextPart",
    "WebSearchUnavailable",
    "get_llm",
    "web_search_provider",
]
