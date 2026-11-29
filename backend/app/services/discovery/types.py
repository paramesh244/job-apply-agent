from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.models.enums import WorkMode


@dataclass(frozen=True)
class Board:
    """One company's job board on a hiring system, e.g. ("lever", "razorpay")."""

    ats: str  # greenhouse | lever | ashby | workable | smartrecruiters | workday
    board: str  # the company's id on it; Workday: "<tenant>.wd<N>/<site>"
    company: str = ""


@dataclass(frozen=True)
class SearchQuery:
    keywords: str
    location: str | None
    max_age_hours: int
    limit: int = 25
    remote_only: bool = False
    # Career sites only: boards found on earlier runs to check again, and companies to skip.
    boards: tuple[Board, ...] = ()
    exclude_companies: tuple[str, ...] = ()
    user_id: uuid.UUID | None = None  # whose LLM budget the web search counts against


@dataclass
class Applicants:
    """Applicant count as a range: an exact count N is [N, N]; "Over 100" is [101, None]."""

    lower: int | None
    upper: int | None
    text: str | None = None


@dataclass
class Found:
    """One posting from a platform's search results, normalized."""

    platform: str
    external_id: str
    title: str
    company: str
    url: str
    location: str | None = None
    apply_url: str | None = None
    posted_at: datetime | None = None
    # Age as a range in hours: exact timestamps give [h, h]; "1 day ago" gives [24, 48].
    age_min_h: float | None = None
    age_max_h: float | None = None
    posted_text: str | None = None
    description: str | None = None
    skills: list[str] = field(default_factory=list)
    exp_min: float | None = None
    exp_max: float | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    work_mode: WorkMode | None = None
    employment_type: str | None = None
    applicants: Applicants | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Details:
    """What the job's own page adds: the applicant count and the full description."""

    description: str | None = None
    applicants: Applicants | None = None
    employment_type: str | None = None
    still_open: bool = True


class SourceError(Exception):
    """The platform refused or failed the request. The message is safe to show the user."""


class Source(Protocol):
    platform: str

    async def search(self, query: SearchQuery) -> list[Found]: ...

    async def details(self, external_id: str, url: str) -> Details: ...
