"""Web search for job pages on companies' career sites.

One search per title and location, limited to the hiring systems in `ats.py`. Brave Search's API is
used when BRAVE_SEARCH_API_KEY is set; otherwise DuckDuckGo's HTML page, which works without a key
but limits automated searches (it answers with a challenge page instead of results).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup

from app.config import get_settings

SITES = (
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "jobs.lever.co",
    "jobs.ashbyhq.com",
    "apply.workable.com",
    "jobs.smartrecruiters.com",
    "myworkdayjobs.com",
)
RESULTS = 20
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
DDG_URL = "https://html.duckduckgo.com/html/"


class SearchError(Exception):
    """The search engine refused or failed. The message is safe to show the user."""


@dataclass(frozen=True)
class Hit:
    url: str
    title: str


def web_query(keywords: str, location: str | None, *, remote_only: bool = False) -> str:
    where = "remote" if remote_only else (location or "")
    sites = " OR ".join(f"site:{s}" for s in SITES)
    return " ".join(p for p in (f'"{keywords}"', where, f"({sites})") if p)


def _freshness(max_age_hours: int) -> str:
    return "d" if max_age_hours <= 24 else "w" if max_age_hours <= 168 else "m"


async def _brave(client: httpx.AsyncClient, key: str, query: str, max_age_hours: int) -> list[Hit]:
    try:
        r = await client.get(
            BRAVE_URL,
            params={"q": query, "count": RESULTS, "freshness": f"p{_freshness(max_age_hours)}"},
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
        )
    except httpx.HTTPError as e:
        raise SearchError(f"couldn't reach Brave Search ({type(e).__name__})") from e
    if r.status_code in (401, 403):
        raise SearchError("Brave Search rejected the API key (BRAVE_SEARCH_API_KEY)")
    if r.status_code == 429:
        raise SearchError("Brave Search's rate limit for this API key was reached")
    if r.status_code != 200:
        raise SearchError(f"Brave Search failed (HTTP {r.status_code})")
    results = (r.json().get("web") or {}).get("results") or []
    return [Hit(x["url"], x.get("title") or "") for x in results if x.get("url")]


def parse_duckduckgo(page: str) -> list[Hit]:
    soup = BeautifulSoup(page, "html.parser")
    hits = []
    for a in soup.select("a.result__a"):
        href = str(a.get("href") or "")
        if "duckduckgo.com/l/" in href:  # a redirect link; the target is in `uddg`
            href = (parse_qs(urlsplit(href).query).get("uddg") or [""])[0]
        if href.startswith("http"):
            hits.append(Hit(href, " ".join(a.get_text(" ", strip=True).split())))
    return hits


async def _duckduckgo(client: httpx.AsyncClient, query: str, max_age_hours: int) -> list[Hit]:
    try:
        r = await client.post(
            DDG_URL,
            data={"q": query, "df": _freshness(max_age_hours)},
            headers={"Referer": "https://html.duckduckgo.com/"},
        )
    except httpx.HTTPError as e:
        raise SearchError(f"couldn't reach DuckDuckGo ({type(e).__name__})") from e
    if r.status_code == 202 or "anomaly" in r.text[:20000].lower():
        raise SearchError(
            "DuckDuckGo is limiting automated searches right now. Set BRAVE_SEARCH_API_KEY for reliable "
            "career-site searches"
        )
    if r.status_code != 200:
        raise SearchError(f"DuckDuckGo search failed (HTTP {r.status_code})")
    return parse_duckduckgo(r.text)[:RESULTS]


async def web_search(client: httpx.AsyncClient, query: str, *, max_age_hours: int) -> list[Hit]:
    key = get_settings().brave_search_api_key
    if key is not None and key.get_secret_value():
        return await _brave(client, key.get_secret_value(), query, max_age_hours)
    return await _duckduckgo(client, query, max_age_hours)
