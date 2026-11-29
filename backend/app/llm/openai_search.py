"""OpenAI implementation of WebSearchProvider: the Responses API's built-in `web_search` tool.

- Results are limited to `allowed_domains` by the tool's own filter (subdomains included).
- Pages come from three places, merged: every source a search consulted
  (`include=["web_search_call.action.sources"]`), the answer's `url_citation` annotations (these
  also carry titles), and URLs written in the answer text.
- `max_tool_calls` caps the searches per request; `search_context_size: "low"` keeps the search
  content tokens (billed at model rates) small, since only the URLs are needed.
"""

from __future__ import annotations

import re
from typing import Any

import openai
from openai.types.responses import ResponseFunctionWebSearch, ResponseOutputMessage, ResponseOutputText
from openai.types.responses.response_function_web_search import ActionSearch
from openai.types.responses.response_output_text import AnnotationURLCitation

from app.llm.provider import LLMError, Usage
from app.llm.web_search import WebHit, WebSearchResult

INSTRUCTIONS = (
    "You find current job openings on companies' career sites. Search the web for the job described, "
    "trying a few different phrasings. Finish with the URL of every matching job posting you found, "
    "one per line, and nothing else."
)
_URL = re.compile(r"https?://[^\s)\]>\"']+")


class OpenAIWebSearch:
    def __init__(self, api_key: str | None = None, *, max_retries: int = 2, client: Any = None) -> None:
        # api_key=None lets the SDK read OPENAI_API_KEY from the environment.
        self.client = client or openai.AsyncOpenAI(api_key=api_key, max_retries=max_retries, timeout=120.0)

    async def search(
        self, prompt: str, *, allowed_domains: list[str], max_searches: int, model: str
    ) -> WebSearchResult:
        try:
            resp = await self.client.responses.create(
                model=model,
                instructions=INSTRUCTIONS,
                input=prompt,
                tools=[
                    {
                        "type": "web_search",
                        "filters": {"allowed_domains": allowed_domains},
                        "search_context_size": "low",
                    }
                ],
                tool_choice="required",
                include=["web_search_call.action.sources"],
                max_tool_calls=max_searches,
                reasoning={"effort": "low"},
                store=False,
            )
        except openai.AuthenticationError as e:
            raise LLMError("OpenAI rejected the API key (OPENAI_API_KEY)") from e
        except openai.RateLimitError as e:
            raise LLMError("OpenAI's rate limit or quota was reached") from e
        except openai.APIConnectionError as e:
            raise LLMError("couldn't reach OpenAI") from e
        except openai.APIStatusError as e:
            raise LLMError(f"OpenAI web search failed (HTTP {e.status_code})") from e

        hits: dict[str, WebHit] = {}

        def add(url: str | None, title: str = "") -> None:
            url = (url or "").strip().rstrip(".,;")
            if url.startswith("http") and (url not in hits or (title and not hits[url].title)):
                hits[url] = WebHit(url, title)

        searches = 0
        for item in resp.output or []:
            if isinstance(item, ResponseFunctionWebSearch) and isinstance(item.action, ActionSearch):
                searches += 1  # opening or reading a page isn't a billed search
                for source in item.action.sources or []:
                    add(source.url)
            elif isinstance(item, ResponseOutputMessage):
                for part in item.content or []:
                    if not isinstance(part, ResponseOutputText):
                        continue
                    for note in part.annotations or []:
                        if isinstance(note, AnnotationURLCitation):
                            add(note.url, note.title or "")
                    for url in _URL.findall(part.text or ""):
                        add(url)

        u = resp.usage
        cached = (u.input_tokens_details.cached_tokens or 0) if u and u.input_tokens_details else 0
        usage = Usage(
            input_tokens=(u.input_tokens - cached) if u else 0,
            output_tokens=u.output_tokens if u else 0,
            cache_read_tokens=cached,
        )
        return WebSearchResult(
            hits=list(hits.values()),
            model=resp.model or model,
            usage=usage,
            searches=searches,
            request_id=getattr(resp, "_request_id", None),
        )
