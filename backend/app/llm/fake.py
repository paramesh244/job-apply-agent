"""Deterministic provider for tests and offline development (LLM_PROVIDER=fake)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from app.llm.provider import LLMRequest, LLMResult, T, Usage

Responder = Callable[[LLMRequest[Any]], BaseModel | dict[str, Any]] | BaseModel | dict[str, Any]


class FakeProvider:
    def __init__(self, responders: dict[str, Responder] | None = None):
        self.responders: dict[str, Responder] = dict(responders or {})
        self.calls: list[tuple[str, LLMRequest[Any]]] = []

    def on(self, purpose: str, responder: Responder) -> None:
        self.responders[purpose] = responder

    async def structured(self, req: LLMRequest[T], *, model: str, effort: str | None) -> LLMResult[T]:
        self.calls.append((model, req))
        r = self.responders.get(req.purpose)
        if r is None:
            # Offline dev (LLM_PROVIDER=fake): fall back to the schema's empty/default value, e.g. an
            # empty resume the user can fill in by hand.
            try:
                out: BaseModel | dict[str, Any] = req.schema()
            except Exception as e:
                raise KeyError(f"FakeProvider has no responder for purpose {req.purpose!r}") from e
        else:
            out = r(req) if callable(r) else r
        data = (
            out
            if isinstance(out, req.schema)
            else req.schema.model_validate(out.model_dump() if isinstance(out, BaseModel) else out)
        )
        return LLMResult(
            data=data,
            model=model,
            usage=Usage(input_tokens=1000, output_tokens=200),
            stop_reason="end_turn",
            request_id="fake",
        )
