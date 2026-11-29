"""Career sites: jobs on companies' own job boards, found without a list of companies.

Companies come from two places. `find_boards` takes companies the agent has seen hiring for jobs
like the user's (on LinkedIn, Naukri...) and looks for their boards on the hiring systems most career
sites run on (Greenhouse, Lever, Ashby, Workable, SmartRecruiters); the pipeline remembers the boards
in `career_boards`. `search` has an LLM search the web (its built-in search tool, see
app.llm.web_search) for job pages with the title on those systems
and Workday, then reads each board it turned up, plus the remembered boards the pipeline passes, and
keeps the jobs that fit. Companies on the search profile's never-apply list are skipped before their
board is read.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace

import httpx

from app.models.enums import WorkMode
from app.services.discovery.career.ats import (
    SERVER_SEARCH,
    BoardError,
    Posting,
    board_from_url,
    company_from_title,
    display_name,
    fetch_board,
    fetch_details,
    probe,
)
from app.services.discovery.career.search import SearchError, search_prompt, web_search
from app.services.discovery.matching import title_similarity
from app.services.discovery.parse import detect_work_mode, location_matches, norm_company
from app.services.discovery.types import Board, Details, Found, SearchQuery, SourceError

log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
MAX_SEARCH_BOARDS = 12  # boards read per search, from the web results
PARALLEL = 4
BOARD_TTL_S = 600  # one run searches several titles; read each board once
TITLE_MATCH = 0.6  # title_similarity at or above this keeps the job; "Staff Engineer" alone scores 0.5


def http_client() -> httpx.AsyncClient:
    """Tests replace this with one on a mock transport."""
    return httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True)


def _excluded(company: str, excluded: list[str]) -> bool:
    n = norm_company(company)
    return any(x in n for x in excluded)


def fits(p: Posting, q: SearchQuery) -> bool:
    """The job is the title asked for, in the place asked for, and fresh enough. Unknown location
    or age is kept; the pipeline's filters decide those with the rest of the profile."""
    if title_similarity(p.title, [q.keywords])[0] < TITLE_MATCH:
        return False
    mode = p.work_mode or detect_work_mode(p.title, p.location)
    if q.remote_only and mode not in (None, WorkMode.remote):
        return False
    if (
        q.location
        and not q.remote_only
        and p.location
        and mode != WorkMode.remote
        and not location_matches(p.location, [q.location])
    ):
        return False
    return not (p.age and p.age[0] >= q.max_age_hours)


def _found(b: Board, company: str, p: Posting) -> Found:
    return Found(
        platform="career_sites",
        external_id=f"{b.ats}:{b.board}:{p.id}"[:200],
        title=p.title,
        company=company,
        url=p.url,
        location=p.location,
        apply_url=p.apply_url,
        age_min_h=p.age[0] if p.age else None,
        age_max_h=p.age[1] if p.age else None,
        posted_text=p.posted_text,
        description=p.description,
        work_mode=p.work_mode or detect_work_mode(p.title, p.location),
        employment_type=p.employment_type,
        raw={"board": {"ats": b.ats, "board": b.board, "company": company}},
    )


class CareerSitesSource:
    platform = "career_sites"

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str, str], tuple[float, list[Posting]]] = {}

    async def _board(self, client: httpx.AsyncClient, b: Board, keywords: str) -> list[Posting]:
        key = (b.ats, b.board, keywords.lower() if b.ats in SERVER_SEARCH else "")
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < BOARD_TTL_S:
            return hit[1]
        postings = await fetch_board(client, b, keywords=keywords)
        if len(self._cache) > 500:
            self._cache = {k: v for k, v in self._cache.items() if time.monotonic() - v[0] < BOARD_TTL_S}
        self._cache[key] = (time.monotonic(), postings)
        return postings

    async def find_boards(self, companies: list[str]) -> dict[str, list[Board]]:
        """Each company's boards with open jobs, found by trying likely ids (see ats.probe)."""
        async with http_client() as client:
            gate = asyncio.Semaphore(PARALLEL)

            async def one(company: str) -> tuple[str, list[Board]]:
                async with gate:
                    return company, await probe(company, lambda b: self._board(client, b, ""))

            return dict(await asyncio.gather(*(one(c) for c in companies)))

    async def search(self, query: SearchQuery) -> list[Found]:
        excluded = [n for c in query.exclude_companies if (n := norm_company(c))]
        boards: dict[tuple[str, str], Board] = {}
        search_error = None
        try:
            hits = await web_search(
                search_prompt(
                    query.keywords,
                    query.location,
                    max_age_hours=query.max_age_hours,
                    remote_only=query.remote_only,
                ),
                user_id=query.user_id,
            )
        except SearchError as e:
            hits, search_error = [], str(e)
        for h in hits:
            b = board_from_url(h.url)
            if b and (b.ats, b.board) not in boards and len(boards) < MAX_SEARCH_BOARDS:
                boards[(b.ats, b.board)] = replace(b, company=b.company or company_from_title(h.title, b))
        for b in query.boards:
            boards.setdefault((b.ats, b.board), b)
        todo = [b for b in boards.values() if not _excluded(display_name(b), excluded)]

        async with http_client() as client:
            gate = asyncio.Semaphore(PARALLEL)

            async def read(b: Board) -> list[Posting] | BoardError:
                async with gate:
                    try:
                        return await self._board(client, b, query.keywords)
                    except BoardError as e:
                        log.info(
                            "career board unreadable", extra={"ats": b.ats, "board": b.board, "err": str(e)}
                        )
                        return e

            results = await asyncio.gather(*(read(b) for b in todo))

        found: list[Found] = []
        failed = 0
        for b, result in zip(todo, results, strict=True):
            if isinstance(result, BoardError):
                failed += 1
                continue
            for p in result:
                company = p.company or display_name(b)
                if fits(p, query) and not _excluded(company, excluded):
                    found.append(_found(b, company, p))
        # A limited web search only fails the run when there were no boards to fall back on.
        if not found and search_error and failed == len(todo):
            raise SourceError(f"Career sites search failed: {search_error}")
        if not found and todo and failed == len(todo):
            raise SourceError(f"Career sites search failed: none of the {len(todo)} job boards could be read")
        # Freshest first; unknown ages last.
        found.sort(key=lambda f: f.age_min_h if f.age_min_h is not None else float("inf"))
        return found[: query.limit]

    async def details(self, external_id: str, url: str) -> Details:
        ats, board, job_id = external_id.split(":", 2)
        async with http_client() as client:
            return await fetch_details(client, Board(ats, board), job_id)
