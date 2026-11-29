"""OpenAI web search adapter against a mocked Responses API (the SDK runs on httpx2)."""

import json
from typing import Any

import httpx2
import openai
import pytest

from app.llm.openai_search import OpenAIWebSearch
from app.llm.provider import LLMError

DOMAINS = ["greenhouse.io", "lever.co"]


def response_body() -> dict[str, Any]:
    text = (
        "https://jobs.lever.co/globex/abc\n"
        "https://job-boards.greenhouse.io/acme/jobs/1.\n"
        "https://boards.greenhouse.io/initech/jobs/9"
    )
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": "gpt-5.5-2026-09-01",
        "output": [
            {
                "type": "web_search_call", "id": "ws_1", "status": "completed",
                "action": {"type": "search", "query": "backend engineer bengaluru", "sources": [
                    {"type": "url", "url": "https://job-boards.greenhouse.io/acme/jobs/1"},
                    {"type": "url", "url": "https://jobs.lever.co/globex/abc"},
                ]},
            },
            {"type": "web_search_call", "id": "ws_2", "status": "completed",
             "action": {"type": "open_page", "url": "https://jobs.lever.co/globex/abc"}},
            {
                "type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": [
                    {"type": "url_citation", "url": "https://jobs.lever.co/globex/abc",
                     "title": "Globex - Backend Developer", "start_index": 0, "end_index": 32},
                ]}],
            },
        ],
        "usage": {"input_tokens": 1200, "input_tokens_details": {"cached_tokens": 200}, "output_tokens": 80,
                  "output_tokens_details": {"reasoning_tokens": 40}, "total_tokens": 1280},
    }  # fmt: skip


def adapter(handler: Any) -> OpenAIWebSearch:
    http = openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
    return OpenAIWebSearch(client=openai.AsyncOpenAI(api_key="test", http_client=http, max_retries=0))


async def test_collects_sources_citations_and_text_urls() -> None:
    sent: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        assert req.url.path == "/v1/responses"
        sent.append(json.loads(req.content))
        return httpx2.Response(200, json=response_body())

    result = await adapter(handler).search("Backend Engineer jobs", allowed_domains=DOMAINS, max_searches=3,
                                           model="gpt-5.5")  # fmt: skip
    body = sent[0]
    assert body["tools"] == [
        {"type": "web_search", "filters": {"allowed_domains": DOMAINS}, "search_context_size": "low"}
    ]
    assert body["include"] == ["web_search_call.action.sources"] and body["max_tool_calls"] == 3
    assert (body["model"], body["input"], body["tool_choice"]) == (
        "gpt-5.5",
        "Backend Engineer jobs",
        "required",
    )
    # Sources first, then citations (which add titles), then URLs only named in the text; deduplicated.
    assert [(h.url, h.title) for h in result.hits] == [
        ("https://job-boards.greenhouse.io/acme/jobs/1", ""),
        ("https://jobs.lever.co/globex/abc", "Globex - Backend Developer"),
        ("https://boards.greenhouse.io/initech/jobs/9", ""),
    ]
    assert result.searches == 1  # opening a page isn't a billed search
    assert (result.usage.input_tokens, result.usage.cache_read_tokens, result.usage.output_tokens) == (
        1000,
        200,
        80,
    )
    assert result.model == "gpt-5.5-2026-09-01"


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "OpenAI rejected the API key"), (429, "rate limit or quota"), (500, r"failed \(HTTP 500\)")],
)
async def test_errors_are_readable(status: int, message: str) -> None:
    def handler(req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json={"error": {"message": "nope", "type": "x"}})

    with pytest.raises(LLMError, match=message):
        await adapter(handler).search("x", allowed_domains=DOMAINS, max_searches=1, model="gpt-5.5")
