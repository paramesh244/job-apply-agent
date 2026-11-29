"""Model-agnostic web search: an LLM searches the web with its own built-in search tool and returns
the pages it found. Used to find job pages on companies' career sites.

Separate from `LLMProvider` because the provider doing web search needn't be the one that reads
and tailors resumes (today: OpenAI's web search tool, Claude for everything else).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.llm.provider import LLMError, Usage


class WebSearchUnavailable(LLMError):
    """No web search provider is configured."""


@dataclass(frozen=True)
class WebHit:
    url: str
    title: str = ""


@dataclass
class WebSearchResult:
    hits: list[WebHit]
    model: str
    usage: Usage = field(default_factory=Usage)
    searches: int = 0  # search tool calls made, billed per call on top of tokens
    request_id: str | None = None


class WebSearchProvider(Protocol):
    async def search(
        self, prompt: str, *, allowed_domains: list[str], max_searches: int, model: str
    ) -> WebSearchResult: ...


class FakeWebSearch:
    """Deterministic web search for tests: returns the hits registered for the first prompt
    substring that matches, else none."""

    def __init__(self, hits: dict[str, list[WebHit]] | None = None) -> None:
        self.hits = dict(hits or {})
        self.calls: list[tuple[str, list[str]]] = []

    async def search(
        self, prompt: str, *, allowed_domains: list[str], max_searches: int, model: str
    ) -> WebSearchResult:
        self.calls.append((prompt, allowed_domains))
        found = next((h for key, h in self.hits.items() if key in prompt), [])
        return WebSearchResult(hits=list(found), model=model, usage=Usage(input_tokens=500, output_tokens=50),
                               searches=1, request_id="fake")  # fmt: skip
