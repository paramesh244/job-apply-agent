"""Anthropic implementation of LLMProvider (official `anthropic` SDK, structured outputs).

- Structured output: `client.messages.parse(output_format=<PydanticModel>)` -> `parsed_output`.
- Prompt caching: the stable system prompt and per-user context are sent as system blocks with
  `cache_control` on the last stable block, so the profile prefix is reused across JDs.
- Thinking: current models think adaptively by default; depth is controlled with
  `output_config.effort` per purpose (see Settings.llm_efforts).
- Refusals: `stop_reason == "refusal"` is checked before reading content. Server-side fallback
  (`fallbacks: "default"`) is opt-in via LLM_REFUSAL_FALLBACK (Claude API only).
"""

from __future__ import annotations

import base64
import logging
from typing import Any

import anthropic

from app.llm.provider import (
    DocumentPart,
    LLMInvalidOutput,
    LLMRefusal,
    LLMRequest,
    LLMResult,
    LLMTruncated,
    T,
    TextPart,
    Usage,
)

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    def __init__(self, api_key: str | None = None, *, refusal_fallback: bool = True, max_retries: int = 3):
        # api_key=None lets the SDK resolve credentials from the environment.
        self.client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=max_retries, timeout=300.0)
        self.refusal_fallback = refusal_fallback

    @staticmethod
    def _system_blocks(req: LLMRequest[Any]) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = [{"type": "text", "text": req.system}]
        if req.context:
            blocks.append({"type": "text", "text": req.context})
        blocks[-1]["cache_control"] = {"type": "ephemeral"}
        return blocks

    @staticmethod
    def _content(req: LLMRequest[Any]) -> list[dict[str, Any]]:
        docs, texts = [], []
        for part in req.content:
            if isinstance(part, DocumentPart):
                docs.append(
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": part.media_type,
                            "data": base64.standard_b64encode(part.data).decode(),
                        },
                    }
                )
            elif isinstance(part, TextPart):
                texts.append({"type": "text", "text": part.text})
        return docs + texts  # documents before text

    async def structured(self, req: LLMRequest[T], *, model: str, effort: str | None) -> LLMResult[T]:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": req.max_tokens,
            "system": self._system_blocks(req),
            "messages": [{"role": "user", "content": self._content(req)}],
            "output_format": req.schema,
        }
        if effort and not model.startswith("claude-haiku"):
            kwargs["output_config"] = {"effort": effort}
        if self.refusal_fallback:
            kwargs["extra_headers"] = {"anthropic-beta": FALLBACK_BETA}
            kwargs["extra_body"] = {"fallbacks": "default"}

        resp = await self.client.messages.parse(**kwargs)

        usage = Usage(
            input_tokens=getattr(resp.usage, "input_tokens", 0) or 0,
            output_tokens=getattr(resp.usage, "output_tokens", 0) or 0,
            cache_read_tokens=getattr(resp.usage, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(resp.usage, "cache_creation_input_tokens", 0) or 0,
        )
        request_id = getattr(resp, "_request_id", None)

        if resp.stop_reason == "refusal":
            details = getattr(resp, "stop_details", None)
            raise LLMRefusal(getattr(details, "category", None), getattr(details, "explanation", None))
        if resp.stop_reason == "max_tokens":
            raise LLMTruncated(f"{req.purpose}: output truncated at max_tokens={req.max_tokens}")

        parsed = getattr(resp, "parsed_output", None)
        if parsed is None:
            raise LLMInvalidOutput(f"{req.purpose}: no structured output (stop_reason={resp.stop_reason})")

        if resp.model != model:
            log.info("llm call served by fallback model", extra={"requested": model, "served": resp.model})
        return LLMResult(
            data=parsed,
            model=resp.model,
            usage=usage,
            stop_reason=resp.stop_reason,
            request_id=request_id,
        )
