"""Naukri and Indeed through JobSpy (public endpoints, no login).

JobSpy is synchronous and logs failures instead of raising them, so each call runs in a thread and
its error logs are turned into a SourceError: "0 jobs" and "blocked" must not look the same.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, TypeVar

from app.models.enums import WorkMode
from app.services.discovery.parse import (
    age_from_date,
    age_from_datetime,
    applicants_exact,
    detect_work_mode,
    experience_from_text,
    html_to_text,
)
from app.services.discovery.types import Details, Found, SearchQuery, SourceError

T = TypeVar("T")


class _ErrorCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@contextmanager
def _capture_errors(name: str) -> Iterator[_ErrorCapture]:
    logger = logging.getLogger(f"JobSpy:{name}")
    handler = _ErrorCapture()
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.WARNING)  # JobSpy logs every page at INFO
    try:
        yield handler
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)


async def _run(name: str, label: str, fn: Callable[[], T]) -> T:
    def call() -> T:
        with _capture_errors(name) as errors:
            result = fn()
        if errors.messages and not result:
            raise SourceError(f"{label} search failed: {errors.messages[0]}")
        return result

    return await asyncio.to_thread(call)


def _salary(post: Any) -> tuple[int | None, int | None, str | None]:
    comp = getattr(post, "compensation", None)
    if comp is None or getattr(comp.interval, "value", None) not in (None, "yearly"):
        return (None, None, None)
    lo = int(comp.min_amount) if comp.min_amount else None
    hi = int(comp.max_amount) if comp.max_amount else None
    return (lo, hi, comp.currency or None)


def _employment_type(post: Any) -> str | None:
    types = getattr(post, "job_type", None) or []
    return (
        ", ".join(t.value[0].replace("_", " ") if isinstance(t.value, tuple) else str(t.value) for t in types)
        or None
    )


def _location(post: Any) -> str | None:
    loc = getattr(post, "location", None)
    if loc is None:
        return None
    parts = [loc.city, loc.state]
    return ", ".join(p for p in parts if p) or None


# ---------- Naukri ----------


class NaukriSource:
    platform = "naukri"

    async def search(self, query: SearchQuery) -> list[Found]:
        from jobspy.model import ScraperInput, Site
        from jobspy.naukri import Naukri

        raw: dict[str, dict[str, Any]] = {}

        class _Naukri(Naukri):
            def _process_job(self, job: dict) -> Any:  # keep the raw record: exact createdDate etc.
                post = super()._process_job(job)
                if post is not None:
                    raw[str(job["jobId"])] = job
                return post

        def call() -> Any:
            return (
                _Naukri()
                .scrape(
                    ScraperInput(
                        site_type=[Site.NAUKRI],
                        search_term=query.keywords,
                        location=query.location,
                        hours_old=query.max_age_hours,
                        results_wanted=query.limit,
                        is_remote=query.remote_only,
                    )
                )
                .jobs
            )

        posts = await _run("Naukri", "Naukri", call)
        out = []
        for post in posts:
            job_id = (post.id or "").removeprefix("nk-")
            job = raw.get(job_id, {})
            created = job.get("createdDate") or 0
            posted_at = datetime.fromtimestamp(created / 1000, UTC) if created else None
            age = (
                age_from_datetime(posted_at)
                if posted_at
                else (age_from_date(post.date_posted) if post.date_posted else None)
            )
            exp_min, exp_max = experience_from_text(post.experience_range)
            lo, hi, cur = _salary(post)
            wfh = (post.work_from_home_type or "").lower()
            mode = (
                WorkMode.remote
                if "remote" in wfh
                else WorkMode.hybrid
                if "hybrid" in wfh
                else WorkMode.onsite
                if "office" in wfh
                else None
            )
            out.append(
                Found(
                    platform="naukri",
                    external_id=job_id,
                    title=post.title,
                    company=post.company_name or "",
                    location=_location(post),
                    url=post.job_url,
                    posted_at=posted_at,
                    age_min_h=age[0] if age else None,
                    age_max_h=age[1] if age else None,
                    posted_text=job.get("footerPlaceholderLabel") or None,  # e.g. "Just Now", "2 Days Ago"
                    skills=[s.strip() for s in post.skills or [] if s.strip()],
                    exp_min=exp_min,
                    exp_max=exp_max,
                    salary_min=lo,
                    salary_max=hi,
                    salary_currency=cur,
                    work_mode=mode,
                    employment_type=_employment_type(post),
                    raw={"experience": post.experience_range, "work_from_home": post.work_from_home_type},
                )
            )
        return out

    async def details(self, external_id: str, url: str) -> Details:
        from jobspy.naukri import Naukri
        from jobspy.naukri.constant import job_page_headers
        from jobspy.naukri.util import generate_nkparam
        from jobspy.util import create_session

        def call() -> Details:
            session = create_session()
            try:
                r = session.get(
                    f"{Naukri.job_page_url}/{external_id}",
                    headers=job_page_headers | {"nkparam": generate_nkparam(external_id)},
                )
            except Exception as e:  # noqa: BLE001 - network errors of any kind
                raise SourceError(f"Couldn't open the Naukri job page ({type(e).__name__}).") from e
            if r.status_code in (404, 410):
                return Details(still_open=False)
            if r.status_code != 200:
                raise SourceError(f"Couldn't open the Naukri job page (HTTP {r.status_code}).")
            job = (r.json() or {}).get("jobDetails")
            if not job:
                return Details(still_open=False)
            text = html_to_text(job.get("description"))
            count = job.get("applyCount")
            return Details(
                description=text or None,
                applicants=applicants_exact(int(count))
                if isinstance(count, int | str) and str(count).isdigit()
                else None,
                employment_type=job.get("employmentType") or job.get("jobType") or None,
            )

        return await asyncio.to_thread(call)


# ---------- Indeed ----------


class IndeedSource:
    platform = "indeed"

    async def search(self, query: SearchQuery) -> list[Found]:
        from jobspy.indeed import Indeed
        from jobspy.model import Country, ScraperInput, Site

        def call() -> Any:
            return (
                Indeed()
                .scrape(
                    ScraperInput(
                        site_type=[Site.INDEED],
                        search_term=query.keywords,
                        location=query.location,
                        distance=50,
                        country=Country.INDIA,
                        hours_old=query.max_age_hours,
                        results_wanted=query.limit,
                        is_remote=query.remote_only,
                    )
                )
                .jobs
            )

        posts = await _run("Indeed", "Indeed", call)
        out = []
        for post in posts:
            age = age_from_date(post.date_posted) if post.date_posted else None
            lo, hi, cur = _salary(post)
            location = _location(post)
            out.append(
                Found(
                    platform="indeed",
                    external_id=(post.id or "").removeprefix("in-"),
                    title=post.title,
                    company=post.company_name or "",
                    location=location,
                    url=post.job_url,
                    apply_url=post.job_url_direct,
                    age_min_h=age[0] if age else None,
                    age_max_h=age[1] if age else None,
                    posted_text=post.date_posted.isoformat() if post.date_posted else None,
                    description=_markdown_to_text(post.description),
                    salary_min=lo,
                    salary_max=hi,
                    salary_currency=cur,
                    work_mode=WorkMode.remote if post.is_remote else detect_work_mode(post.title, location),
                    employment_type=_employment_type(post),
                )
            )
        return out

    async def details(self, external_id: str, url: str) -> Details:
        # The description already came with the search results, and Indeed doesn't show applicant
        # counts, so there's nothing worth another request.
        return Details()


def _markdown_to_text(md: str | None) -> str | None:
    if not md:
        return None
    text = re.sub(r"[*_`#>]+", "", md)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip() or None
