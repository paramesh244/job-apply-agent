"""Companies' own job boards on the hiring systems most career sites run on. Each has a public JSON
API, so jobs come with their full description and posting date, and nothing needs signing in to.

`board_from_url` recognises a board from any link to it (the board itself, one of its jobs, an
embed); `probe` finds a company's board from its name; `fetch_board` lists its open jobs;
`fetch_details` reads one job where the list leaves out the description (Workday, SmartRecruiters).
"""

from __future__ import annotations

import html
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from app.models.enums import WorkMode
from app.services.discovery.parse import (
    age_from_date,
    age_from_datetime,
    age_from_text,
    html_to_text,
    norm_company,
)
from app.services.discovery.types import Board, Details

ATS_LABELS = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "workable": "Workable",
    "smartrecruiters": "SmartRecruiters",
    "workday": "Workday",
}
# Systems whose board ids can be guessed from a company's name (Workday's can't).
PROBE_ATS = ("greenhouse", "lever", "ashby", "workable", "smartrecruiters")
# These search on the server, so a board's jobs are fetched per search; the rest are fetched whole.
SERVER_SEARCH = {"smartrecruiters", "workday"}
WORKDAY_PAGES = 2
WORKDAY_PAGE_SIZE = 20

Age = tuple[float, float | None]


class BoardError(Exception):
    """The board couldn't be read. The message is safe to show the user."""


class BoardNotFound(BoardError):
    pass


@dataclass
class Posting:
    """One open job on a board."""

    id: str
    title: str
    url: str
    location: str | None = None
    apply_url: str | None = None
    # Hours since posting, as a range. Greenhouse boards without a first-published date give only a
    # lower bound (hours since the last edit).
    age: Age | None = None
    posted_text: str | None = None
    description: str | None = None
    work_mode: WorkMode | None = None
    employment_type: str | None = None
    company: str | None = None


# ---------- recognising boards ----------

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_LOCALE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")
_WORKDAY_HOST = re.compile(r"^([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com$")
_GREENHOUSE_HOSTS = {
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "boards.eu.greenhouse.io",
    "job-boards.eu.greenhouse.io",
}
_NOT_WORKABLE = {"www", "apply", "jobs", "help", "resources"}


def board_from_url(url: str) -> Board | None:
    """The company board a link points into, or None if it isn't on a system we can read."""
    try:
        u = urlsplit(url.strip())
    except ValueError:
        return None
    if u.scheme not in ("http", "https"):
        return None
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    query = parse_qs(u.query)

    def first(*skip: str) -> str | None:
        rest = [p for p in parts if p not in skip]
        return rest[0] if rest else None

    slug: str | None = None
    ats = ""
    if host in _GREENHOUSE_HOSTS:
        ats, slug = "greenhouse", (query.get("for") or [""])[0] if parts[:1] == ["embed"] else first()
    elif host == "boards-api.greenhouse.io" and parts[:2] == ["v1", "boards"] and len(parts) > 2:
        ats, slug = "greenhouse", parts[2]
    elif host in ("jobs.lever.co", "jobs.eu.lever.co"):
        ats, slug = "lever", first()
    elif host == "jobs.ashbyhq.com":
        ats, slug = "ashby", first()
    elif host == "apply.workable.com":
        ats, slug = "workable", first("api", "v1", "v3", "widget", "accounts")
    elif host.endswith(".workable.com") and host.count(".") == 2 and host.split(".")[0] not in _NOT_WORKABLE:
        ats, slug = "workable", host.split(".")[0]
    elif host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com"):
        ats, slug = "smartrecruiters", first()
    elif m := _WORKDAY_HOST.match(host):
        tenant, wd = m[1], m[2]
        rest = parts[3:] if parts[:2] == ["wday", "cxs"] else [p for p in parts if not _LOCALE.match(p)]
        site = rest[0] if rest else None
        if site and _SLUG.match(site) and site not in ("job", "details"):
            return Board("workday", f"{tenant}.{wd}/{site}", _name(tenant))
        return None
    if not slug or not _SLUG.match(slug) or slug in ("embed", "jobs", "j", "o"):
        return None
    return Board(ats, slug.lower(), "")


def _name(slug: str) -> str:
    """A readable company name from a board id, when the board doesn't say ("acme-labs" -> "Acme Labs")."""
    return " ".join(w.capitalize() for w in re.split(r"[-_.]+", slug) if w)


def company_from_title(title: str, board: Board) -> str:
    """The company in a search result's page title, where the system's format is known:
    Greenhouse "Job Application for X at Acme", Lever "Acme - X", Ashby "X @ Acme"."""
    patterns = {
        "greenhouse": r"\bat\s+(.+?)\s*$",
        "lever": r"^(.+?)\s+-\s+",
        "ashby": r"@\s*(.+?)\s*$",
    }
    pattern = patterns.get(board.ats)
    m = re.search(pattern, title) if pattern else None
    return m[1].strip() if m and len(m[1].strip()) <= 100 else ""


def board_ids(company: str) -> list[str]:
    """Likely board ids for a company: "Razorpay Software Pvt Ltd" -> razorpaysoftware,
    razorpay-software, razorpay."""
    words = norm_company(company).split()
    ids = ["".join(words), "-".join(words)]
    if len(words) > 1 and len(words[0]) >= 4:
        ids.append(words[0])
    return [i for i in dict.fromkeys(ids) if i and _SLUG.match(i)]


def _same_company(company: str, board_id: str, postings: list[Posting]) -> bool:
    """Whether a board found by guessing its id is really this company's. Where the system names the
    company, the names must share their first word; where it doesn't (Lever, Ashby), the id must be
    the company's whole name, not just its first word."""
    names = {p.company for p in postings if p.company}
    if names:
        mine = norm_company(company).split()[:1]
        return any(norm_company(n).split()[:1] == mine for n in names)
    words = norm_company(company).split()
    return board_id in ("".join(words), "-".join(words))


async def probe(company: str, fetch: Callable[[Board], Awaitable[list[Posting]]]) -> list[Board]:
    """The company's boards that have open jobs, on each system whose ids can be guessed."""
    found = []
    for ats in PROBE_ATS:
        for board_id in board_ids(company):
            b = Board(ats, board_id, company)
            try:
                postings = await fetch(b)
            except BoardError:
                continue
            # SmartRecruiters and Ashby answer for any id, so an empty board doesn't prove anything.
            if postings and _same_company(company, board_id, postings):
                found.append(b)
                break
    return found


def display_name(board: Board) -> str:
    if board.company:
        return board.company
    return _name(board.board.split(".")[0] if board.ats == "workday" else board.board)


# ---------- reading boards ----------


async def _json(client: httpx.AsyncClient, method: str, url: str, **kw: Any) -> Any:
    try:
        r = await client.request(method, url, **kw)
    except httpx.HTTPError as e:
        raise BoardError(f"couldn't reach it ({type(e).__name__})") from e
    if r.status_code in (404, 410):
        raise BoardNotFound("no such board or job")
    if r.status_code >= 400:
        raise BoardError(f"HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise BoardError("unexpected response") from e


def _iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _since(dt: datetime | None) -> Age | None:
    return age_from_datetime(dt) if dt else None


def _mode(value: Any) -> WorkMode | None:
    v = re.sub(r"[^a-z]", "", str(value or "").lower())
    return {"remote": WorkMode.remote, "hybrid": WorkMode.hybrid, "onsite": WorkMode.onsite}.get(v)


def _join(*parts: str | None, sep: str = ", ") -> str | None:
    return sep.join(p for p in parts if p) or None


async def _greenhouse(client: httpx.AsyncClient, b: Board) -> list[Posting]:
    data = await _json(
        client,
        "GET",
        f"https://boards-api.greenhouse.io/v1/boards/{b.board}/jobs",
        params={"content": "true"},
    )
    out = []
    for j in data.get("jobs") or []:
        published = _iso(j.get("first_published"))
        updated = _iso(j.get("updated_at"))
        shown = published or updated
        out.append(
            Posting(
                id=str(j["id"]),
                title=j.get("title") or "",
                url=j.get("absolute_url") or f"https://job-boards.greenhouse.io/{b.board}/jobs/{j['id']}",
                location=(j.get("location") or {}).get("name"),
                age=_since(published) or ((age_from_datetime(updated)[0], None) if updated else None),
                posted_text=shown.date().isoformat() if shown else None,
                description=html_to_text(html.unescape(j.get("content") or "")),
                company=j.get("company_name"),
            )
        )
    return out


async def _lever(client: httpx.AsyncClient, b: Board) -> list[Posting]:
    try:
        data = await _json(
            client, "GET", f"https://api.lever.co/v0/postings/{b.board}", params={"mode": "json"}
        )
    except BoardNotFound:  # boards hosted in the EU live on a separate API
        data = await _json(
            client, "GET", f"https://api.eu.lever.co/v0/postings/{b.board}", params={"mode": "json"}
        )
    out = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        lists = [_join(x.get("text"), html_to_text(x.get("content")), sep="\n") for x in j.get("lists") or []]
        created = j.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, UTC) if isinstance(created, int | float) else None
        out.append(
            Posting(
                id=str(j["id"]),
                title=j.get("text") or "",
                url=j.get("hostedUrl") or f"https://jobs.lever.co/{b.board}/{j['id']}",
                apply_url=j.get("applyUrl"),
                location=cats.get("location") or _join(*(cats.get("allLocations") or []), sep=" / "),
                age=_since(posted),
                posted_text=posted.date().isoformat() if posted else None,
                description=_join(j.get("descriptionPlain"), *lists, j.get("additionalPlain"), sep="\n"),
                work_mode=_mode(j.get("workplaceType")),
                employment_type=cats.get("commitment"),
            )
        )
    return out


async def _ashby(client: httpx.AsyncClient, b: Board) -> list[Posting]:
    data = await _json(client, "GET", f"https://api.ashbyhq.com/posting-api/job-board/{b.board}")
    out = []
    for j in data.get("jobs") or []:
        if j.get("isListed") is False:
            continue
        others = [x.get("location") for x in j.get("secondaryLocations") or []]
        published = _iso(j.get("publishedAt"))
        kind = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", j.get("employmentType") or "").capitalize()
        out.append(
            Posting(
                id=str(j["id"]),
                title=j.get("title") or "",
                url=j.get("jobUrl") or f"https://jobs.ashbyhq.com/{b.board}/{j['id']}",
                apply_url=j.get("applyUrl"),
                location=_join(j.get("location"), *others, sep=" / "),
                age=_since(published),
                posted_text=published.date().isoformat() if published else None,
                description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                work_mode=_mode(j.get("workplaceType")) or (WorkMode.remote if j.get("isRemote") else None),
                employment_type=kind or None,
            )
        )
    return out


async def _workable(client: httpx.AsyncClient, b: Board) -> list[Posting]:
    data = await _json(
        client,
        "GET",
        f"https://apply.workable.com/api/v1/widget/accounts/{b.board}",
        params={"details": "true"},
    )
    out = []
    for j in data.get("jobs") or []:
        locs = [x for x in j.get("locations") or [] if not x.get("hidden")] or [
            {"city": j.get("city"), "region": j.get("state"), "country": j.get("country")}
        ]
        day = j.get("published_on") or j.get("created_at")
        try:
            posted = date.fromisoformat(day[:10]) if isinstance(day, str) else None
        except ValueError:
            posted = None
        out.append(
            Posting(
                id=str(j.get("shortcode") or j.get("code")),
                title=j.get("title") or "",
                url=j.get("url") or f"https://apply.workable.com/{b.board}/j/{j.get('shortcode')}/",
                apply_url=j.get("application_url"),
                location=_join(
                    *(_join(x.get("city"), x.get("region"), x.get("country")) for x in locs), sep=" / "
                ),
                age=age_from_date(posted) if posted else None,
                posted_text=posted.isoformat() if posted else None,
                description=html_to_text(j.get("description")),
                work_mode=WorkMode.remote if j.get("telecommuting") else None,
                employment_type=j.get("employment_type") or None,
                company=data.get("name"),
            )
        )
    return out


async def _smartrecruiters(client: httpx.AsyncClient, b: Board, keywords: str) -> list[Posting]:
    data = await _json(
        client,
        "GET",
        f"https://api.smartrecruiters.com/v1/companies/{b.board}/postings",
        params={"limit": 100, "q": keywords},
    )
    out = []
    for j in data.get("content") or []:
        loc = j.get("location") or {}
        released = _iso(j.get("releasedDate"))
        mode = WorkMode.remote if loc.get("remote") else WorkMode.hybrid if loc.get("hybrid") else None
        full = re.sub(r"\s*,(\s*,)+", ",", loc.get("fullLocation") or "").strip(" ,")  # "Lisboa, , Portugal"
        out.append(
            Posting(
                id=str(j["id"]),
                title=j.get("name") or "",
                url=f"https://jobs.smartrecruiters.com/{b.board}/{j['id']}",
                location=full or _join(loc.get("city"), loc.get("region"), loc.get("country")),
                age=_since(released),
                posted_text=released.date().isoformat() if released else None,
                work_mode=mode,
                employment_type=(j.get("typeOfEmployment") or {}).get("label"),
                company=(j.get("company") or {}).get("name"),
            )
        )
    return out


def _workday(board: Board) -> tuple[str, str, str]:
    """(host, tenant, site) of a Workday board."""
    tenant_wd, site = board.board.split("/", 1)
    tenant, wd = tenant_wd.split(".", 1)
    return f"{tenant}.{wd}.myworkdayjobs.com", tenant, site


async def _workday_jobs(client: httpx.AsyncClient, b: Board, keywords: str) -> list[Posting]:
    host, tenant, site = _workday(b)
    out: list[Posting] = []
    for page in range(WORKDAY_PAGES):
        data = await _json(
            client,
            "POST",
            f"https://{host}/wday/cxs/{tenant}/{site}/jobs",
            json={
                "appliedFacets": {},
                "limit": WORKDAY_PAGE_SIZE,
                "offset": page * WORKDAY_PAGE_SIZE,
                "searchText": keywords,
            },
        )
        posts = data.get("jobPostings") or []
        for j in posts:
            path = j.get("externalPath")
            if not path:
                continue
            out.append(
                Posting(
                    id=path,
                    title=j.get("title") or "",
                    url=f"https://{host}/{site}{path}",
                    location=j.get("locationsText"),
                    age=age_from_text(j.get("postedOn")),
                    posted_text=j.get("postedOn"),
                )
            )
        if len(posts) < WORKDAY_PAGE_SIZE:
            break
    return out


async def fetch_board(client: httpx.AsyncClient, board: Board, *, keywords: str = "") -> list[Posting]:
    """The board's open jobs (Workday and SmartRecruiters: those matching `keywords`). Raises
    BoardError."""
    if board.ats == "greenhouse":
        return await _greenhouse(client, board)
    if board.ats == "lever":
        return await _lever(client, board)
    if board.ats == "ashby":
        return await _ashby(client, board)
    if board.ats == "workable":
        return await _workable(client, board)
    if board.ats == "smartrecruiters":
        return await _smartrecruiters(client, board, keywords)
    if board.ats == "workday":
        return await _workday_jobs(client, board, keywords)
    raise BoardError(f"unknown hiring system {board.ats!r}")


async def fetch_details(client: httpx.AsyncClient, board: Board, job_id: str) -> Details:
    """What one job's page adds. Boards that list descriptions need nothing more; none of them show
    applicant counts."""
    try:
        if board.ats == "workday":
            host, tenant, site = _workday(board)
            data = await _json(client, "GET", f"https://{host}/wday/cxs/{tenant}/{site}{job_id}")
            info = data.get("jobPostingInfo") or {}
            return Details(
                description=html_to_text(info.get("jobDescription")),
                employment_type=info.get("timeType"),
                still_open=info.get("canApply", True) is not False,
            )
        if board.ats == "smartrecruiters":
            data = await _json(
                client, "GET", f"https://api.smartrecruiters.com/v1/companies/{board.board}/postings/{job_id}"
            )
            sections = ((data.get("jobAd") or {}).get("sections")) or {}
            parts = [
                _join(
                    (sections.get(k) or {}).get("title"),
                    html_to_text((sections.get(k) or {}).get("text")),
                    sep="\n",
                )
                for k in ("jobDescription", "qualifications", "additionalInformation", "companyDescription")
            ]
            return Details(
                description=_join(*parts, sep="\n"), still_open=data.get("active", True) is not False
            )
    except BoardNotFound:
        return Details(still_open=False)
    return Details()
