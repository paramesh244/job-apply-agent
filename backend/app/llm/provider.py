"""Model-agnostic LLM interface. Business code depends only on this module."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Base class for LLM failures that callers may want to handle."""


class LLMRefusal(LLMError):
    def __init__(self, category: str | None, explanation: str | None):
        super().__init__(f"model declined the request (category={category})")
        self.category = category
        self.explanation = explanation


class LLMTruncated(LLMError):
    """Output hit max_tokens before the structured result was complete."""


class LLMInvalidOutput(LLMError):
    """The response could not be validated against the requested schema."""


class BudgetExceeded(LLMError):
    pass


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class DocumentPart:
    """A binary document (currently PDF) passed natively to the model."""

    data: bytes
    media_type: str = "application/pdf"


ContentPart = TextPart | DocumentPart


@dataclass
class LLMRequest(Generic[T]):
    purpose: str  # e.g. "parse_resume", "jd_extract", "tailor", "judge", "answer"
    system: str  # stable instructions (cached)
    content: list[ContentPart]  # volatile per-call input
    schema: type[T]
    # Stable per-user context (e.g. master profile JSON). Placed after `system` and cached, so the
    # prefix is reused across every JD for the same user.
    context: str | None = None
    max_tokens: int = 16000


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass
class LLMResult(Generic[T]):
    data: T
    model: str
    usage: Usage = field(default_factory=Usage)
    stop_reason: str | None = None
    request_id: str | None = None


class LLMProvider(Protocol):
    async def structured(self, req: LLMRequest[T], *, model: str, effort: str | None) -> LLMResult[T]: ...
