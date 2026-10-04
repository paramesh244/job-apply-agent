"""LinkedIn through its public (logged-out) job pages.

Searching doesn't use the user's saved session, so discovery can't get their account flagged; the
session is only needed later for applying. The public search ignores the "under 10 applicants"
filter, so the applicant count is read from each job's page instead.
"""

from __future__ import annotations

import asyncio
import random
import re
from datetime import date
from typing import Any

import httpx
from bs4 import BeautifulSoup
from bs4.element import Tag

from app.services.discovery.parse import (
    age_from_date,
    age_from_text,
    applicants_from_text,
    detect_work_mode,
    html_to_text,
)
from app.services.discovery.types import Details, Found, SearchQuery, SourceError

BASE = "https://www.linkedin.com"
SEARCH_URL = f"{BASE}/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_URL = f"{BASE}/jobs-guest/jobs/api/jobPosting/{{id}}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
PAGE_SIZE = 10
# Seconds between page requests, so a run looks like a person paging through results.
PAGE_DELAY = (2.0, 4.5)


def _text(el: Tag | None) -> str | None:
    if el is None:
        return None
    t = " ".join(el.get_text(" ", strip=True).split())
    return t or None


def parse_search(html: str) -> list[Found]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[Found] = []
    for card in soup.find_all("div", class_="base-search-card"):
        urn = card.get("data-entity-urn") or ""
        m = re.search(r"(\d{6,})$", str(urn))
        link = card.find("a", class_="base-card__full-link")
        if not m and link and link.get("href"):
            m = re.search(r"-(\d{6,})(?:\?|$)", str(link["href"]))
        title = _text(card.find(class_="base-search-card__title"))
        company = _text(card.find(class_="base-search-card__subtitle"))
        if not (m and title and company):
            continue
        job_id = m[1]
        location = _text(card.find(class_="job-search-card__location"))
        time_tag = card.find("time")
        posted_text = _text(time_tag)
        age = age_from_text(posted_text)
        if age is None and time_tag is not None and time_tag.get("datetime"):
            try:
                age = age_from_date(date.fromisoformat(str(time_tag["datetime"])))
            except ValueError:
                age = None
        out.append(
            Found(
                platform="linkedin",
                external_id=job_id,
                title=title,
                company=company,
                location=location,
                url=f"{BASE}/jobs/view/{job_id}",
                posted_text=posted_text,
                age_min_h=age[0] if age else None,
                age_max_h=age[1] if age else None,
                work_mode=detect_work_mode(title, location),
                raw={"card_location": location, "posted": posted_text},
            )
        )
    return out


def parse_detail(html: str) -> Details:
    soup = BeautifulSoup(html, "html.parser")
    desc_el = soup.find(class_=re.compile(r"show-more-less-html__markup"))
    description = html_to_text(desc_el.decode_contents()) if desc_el else None
    applicants = applicants_from_text(_text(soup.find(class_="num-applicants__caption")))
    criteria: dict[str, Any] = {}
    for item in soup.find_all("li", class_="description__job-criteria-item"):
        k = _text(item.find(class_="description__job-criteria-subheader"))
        v = _text(item.find(class_="description__job-criteria-text"))
        if k and v:
            criteria[k.lower()] = v
    closed = re.search(r"no longer accepting applications", soup.get_text(" ", strip=True), re.I)
    return Details(
        description=description,
        applicants=applicants,
        employment_type=criteria.get("employment type"),
        still_open=not closed,
    )


class LinkedInSource:
    platform = "linkedin"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(headers=HEADERS, timeout=20, follow_redirects=True)
        return self._client

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        try:
            r = await self._http().get(url, params=params)
        except httpx.HTTPError as e:
            raise SourceError(f"Couldn't reach LinkedIn ({type(e).__name__}).") from e
        if r.status_code in (429, 999):
            raise SourceError("LinkedIn is limiting requests right now. The agent will try again later.")
        return r

    async def search(self, query: SearchQuery) -> list[Found]:
        params: dict[str, Any] = {
            "keywords": query.keywords,
            "f_TPR": f"r{query.max_age_hours * 3600}",
            "sortBy": "DD",  # newest first
        }
        if query.location:
            params["location"] = query.location
        if query.remote_only:
            params["f_WT"] = 2
        found: dict[str, Found] = {}
        start = 0
        while len(found) < query.limit:
            r = await self._get(SEARCH_URL, params | {"start": start})
            if r.status_code != 200:
                if start == 0:
                    raise SourceError(f"LinkedIn search failed (HTTP {r.status_code}).")
                break
            page = parse_search(r.text)
            new = [f for f in page if f.external_id not in found]
            for f in new:
                found[f.external_id] = f
            if len(page) < PAGE_SIZE or not new:
                break
            start += len(page)
            await asyncio.sleep(random.uniform(*PAGE_DELAY))  # noqa: S311 - pacing, not crypto
        return list(found.values())[: query.limit]

    async def details(self, external_id: str, url: str) -> Details:
        r = await self._get(DETAIL_URL.format(id=external_id))
        if r.status_code == 404:
            return Details(still_open=False)
        if r.status_code != 200:
            raise SourceError(f"Couldn't open the LinkedIn job page (HTTP {r.status_code}).")
        return parse_detail(r.text)
