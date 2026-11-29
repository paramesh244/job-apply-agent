"""Web search for job pages on companies' career sites, done by an LLM with its built-in web search
tool (see app.llm.web_search). One search per title and location, limited by the tool's domain
filter to the hiring systems in `ats.py`. With no web search provider configured, searches fail
with a SearchError and the source falls back to the boards it already knows.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.llm import LLMService, get_llm
from app.llm.provider import BudgetExceeded, LLMError
from app.llm.web_search import WebSearchUnavailable

# Subdomains are included: boards.greenhouse.io, jobs.lever.co, nvidia.wd5.myworkdayjobs.com...
ATS_DOMAINS = [
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workable.com",
    "smartrecruiters.com",
    "myworkdayjobs.com",
]


class SearchError(Exception):
    """The web search couldn't run. The message is safe to show the user."""


@dataclass(frozen=True)
class Hit:
    url: str
    title: str


def llm() -> LLMService:
    """The LLM service the worker uses (tests replace this)."""
    return get_llm()


def _when(max_age_hours: int) -> str:
    if max_age_hours <= 24:
        return "posted in the last day"
    if max_age_hours <= 168:
        return "posted in the last week"
    return "posted in the last month"


def search_prompt(
    keywords: str, location: str | None, *, max_age_hours: int, remote_only: bool = False
) -> str:
    """e.g. "Backend Engineer jobs in Bengaluru, posted in the last day, on company career sites"."""
    where = " (remote)" if remote_only else f" in {location}" if location else ""
    return f"{keywords} jobs{where}, {_when(max_age_hours)}, on company career sites"


async def web_search(prompt: str, *, user_id: uuid.UUID | None) -> list[Hit]:
    try:
        result = await llm().web_search(
            prompt, user_id=user_id, allowed_domains=ATS_DOMAINS, purpose="career_search"
        )
    except WebSearchUnavailable as e:
        raise SearchError("web search is off: set OPENAI_API_KEY in backend/.env") from e
    except BudgetExceeded as e:
        raise SearchError(f"web search skipped, {e}") from e
    except LLMError as e:
        raise SearchError(f"web search failed: {e}") from e
    return [Hit(h.url, h.title) for h in result.hits]
