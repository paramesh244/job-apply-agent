"""Career sites: recognising job boards, reading each hiring system's API, and the search itself.
HTTP is a mock transport; nothing goes to the network."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.llm.web_search import WebHit, WebSearchResult, WebSearchUnavailable
from app.models.enums import WorkMode
from app.services.discovery.career import search
from app.services.discovery.career.ats import board_from_url, company_from_title, fetch_board, fetch_details
from app.services.discovery.career.search import ATS_DOMAINS, search_prompt
from app.services.discovery.sources import career_sites
from app.services.discovery.sources.career_sites import CareerSitesSource
from app.services.discovery.types import Board, SearchQuery, SourceError

Handler = Callable[[httpx.Request], httpx.Response]


def iso(hours_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()


def client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/Stripe", Board("greenhouse", "stripe")),
        ("https://job-boards.greenhouse.io/acme/jobs/4012345?gh_src=x", Board("greenhouse", "acme")),
        ("https://boards.greenhouse.io/embed/job_board?for=acme", Board("greenhouse", "acme")),
        ("https://boards-api.greenhouse.io/v1/boards/acme/jobs", Board("greenhouse", "acme")),
        ("https://jobs.lever.co/razorpay/0f3b-1234", Board("lever", "razorpay")),
        ("https://jobs.eu.lever.co/acme", Board("lever", "acme")),
        ("https://jobs.ashbyhq.com/notion/abc-123", Board("ashby", "notion")),
        ("https://apply.workable.com/acme-labs/j/ABC123/", Board("workable", "acme-labs")),
        ("https://acme.workable.com/", Board("workable", "acme")),
        ("https://jobs.smartrecruiters.com/Visa/7439-backend-engineer", Board("smartrecruiters", "visa")),
        (
            "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/India/Engineer_JR1",
            Board("workday", "nvidia.wd5/NVIDIAExternalCareerSite", "Nvidia"),
        ),
        (
            "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Careers/jobs",
            Board("workday", "acme.wd1/Careers", "Acme"),
        ),
        ("https://www.workable.com/pricing", None),
        ("https://example.com/careers", None),
        ("https://boards.greenhouse.io/", None),
        ("ftp://jobs.lever.co/acme", None),
    ],
)
def test_board_from_url(url: str, expected: Board | None) -> None:
    assert board_from_url(url) == expected


def test_company_from_search_titles() -> None:
    gh, lever, ashby = Board("greenhouse", "x"), Board("lever", "x"), Board("ashby", "x")
    assert company_from_title("Job Application for Backend Engineer at Acme Corp", gh) == "Acme Corp"
    assert company_from_title("Globex - Senior Backend Developer", lever) == "Globex"
    assert company_from_title("Backend Engineer @ Notion", ashby) == "Notion"
    assert company_from_title("Backend Engineer", Board("workday", "x")) == ""


def test_search_prompt() -> None:
    assert search_prompt("Backend Engineer", "Bengaluru", max_age_hours=24) == (
        "Backend Engineer jobs in Bengaluru, posted in the last day, on company career sites"
    )
    assert search_prompt("Backend Engineer", "Bengaluru", max_age_hours=72, remote_only=True) == (
        "Backend Engineer jobs (remote), posted in the last week, on company career sites"
    )


# ---------- each hiring system ----------


async def test_greenhouse() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/boards/acme/jobs" and req.url.params["content"] == "true"
        return httpx.Response(200, json={"jobs": [
            {"id": 1, "title": "Backend Engineer", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
             "location": {"name": "Bengaluru"}, "first_published": iso(5), "updated_at": iso(1),
             "content": "&lt;p&gt;Requirements:&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;",
             "company_name": "Acme"},
            {"id": 2, "title": "Old", "absolute_url": "u", "updated_at": iso(30)},
        ]})  # fmt: skip

    async with client(handler) as c:
        one, two = await fetch_board(c, Board("greenhouse", "acme"))
    assert (one.id, one.location, one.company) == ("1", "Bengaluru", "Acme")
    assert one.description == "Requirements:\n• Python"
    assert one.age and 4.9 < one.age[0] < 5.1
    # No first-published date: hours since the last edit are only a lower bound on its age.
    assert two.age and two.age[1] is None and 29.9 < two.age[0] < 30.1


async def test_lever_falls_back_to_eu() -> None:
    created = int((datetime.now(UTC) - timedelta(hours=2)).timestamp() * 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.lever.co":
            return httpx.Response(404)
        return httpx.Response(200, json=[{
            "id": "abc", "text": "Backend Developer", "hostedUrl": "https://jobs.eu.lever.co/acme/abc",
            "applyUrl": "https://jobs.eu.lever.co/acme/abc/apply", "createdAt": created,
            "categories": {"location": "Remote", "commitment": "Full-time"}, "workplaceType": "remote",
            "descriptionPlain": "We build APIs.",
            "lists": [{"text": "You have", "content": "<li>Python</li>"}],
        }])  # fmt: skip

    async with client(handler) as c:
        (p,) = await fetch_board(c, Board("lever", "acme"))
    assert (p.title, p.location, p.work_mode, p.employment_type) == (
        "Backend Developer", "Remote", WorkMode.remote, "Full-time",
    )  # fmt: skip
    assert p.description == "We build APIs.\nYou have\n• Python"


async def test_ashby_workable_smartrecruiters() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.ashbyhq.com":
            return httpx.Response(200, json={"jobs": [
                {"id": "a1", "title": "AI Engineer", "location": "Bengaluru",
                 "secondaryLocations": [{"location": "Pune"}], "publishedAt": iso(3),
                 "jobUrl": "https://jobs.ashbyhq.com/acme/a1", "workplaceType": "Hybrid",
                 "employmentType": "FullTime", "descriptionPlain": "LLMs"},
                {"id": "a2", "title": "Hidden", "isListed": False},
            ]})  # fmt: skip
        if req.url.host == "apply.workable.com":
            return httpx.Response(200, json={"name": "Acme Labs", "jobs": [
                {"title": "Python Developer", "shortcode": "XY12", "url": "https://apply.workable.com/acme/j/XY12/",
                 "published_on": datetime.now(UTC).date().isoformat(), "telecommuting": True,
                 "locations": [{"city": "Bengaluru", "region": "Karnataka", "country": "India"}],
                 "description": "<p>Django</p>"},
            ]})  # fmt: skip
        assert req.url.params["q"] == "Backend Engineer"
        return httpx.Response(200, json={"content": [
            {"id": "744", "name": "Backend Engineer", "releasedDate": iso(6), "company": {"name": "Visa"},
             "location": {"city": "Bengaluru", "country": "in", "remote": False},
             "typeOfEmployment": {"label": "Full-time"}},
        ]})  # fmt: skip

    async with client(handler) as c:
        (ashby,) = await fetch_board(c, Board("ashby", "acme"))
        (workable,) = await fetch_board(c, Board("workable", "acme"))
        (sr,) = await fetch_board(c, Board("smartrecruiters", "visa"), keywords="Backend Engineer")
    assert (ashby.location, ashby.work_mode, ashby.employment_type) == (
        "Bengaluru / Pune",
        WorkMode.hybrid,
        "Full time",
    )
    assert (workable.id, workable.company, workable.work_mode) == ("XY12", "Acme Labs", WorkMode.remote)
    assert workable.location == "Bengaluru, Karnataka, India" and workable.description == "Django"
    assert (sr.url, sr.company) == ("https://jobs.smartrecruiters.com/visa/744", "Visa")


async def test_workday_search_and_details() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.method} {req.url.path}")
        if req.method == "POST":
            body = json.loads(req.content)
            assert body["searchText"] == "Backend Engineer" and body["offset"] == 0
            return httpx.Response(200, json={"total": 1, "jobPostings": [
                {"title": "Backend Engineer", "externalPath": "/job/Bengaluru/Backend-Engineer_JR1",
                 "locationsText": "Bengaluru", "postedOn": "Posted 2 Days Ago"},
            ]})  # fmt: skip
        if req.url.path.endswith("JR1"):
            return httpx.Response(
                200, json={"jobPostingInfo": {"jobDescription": "<p>Go</p>", "timeType": "Full time"}}
            )
        return httpx.Response(404)

    board = Board("workday", "acme.wd5/Careers")
    async with client(handler) as c:
        (p,) = await fetch_board(c, board, keywords="Backend Engineer")
        details = await fetch_details(c, board, p.id)
        gone = await fetch_details(c, board, "/job/x/Closed_JR2")
    assert p.url == "https://acme.wd5.myworkdayjobs.com/Careers/job/Bengaluru/Backend-Engineer_JR1"
    assert p.age == (48.0, 72.0)
    assert (details.description, details.employment_type, details.still_open) == ("Go", "Full time", True)
    assert gone.still_open is False
    assert calls[0] == "POST /wday/cxs/acme/Careers/jobs"


# ---------- the search ----------

SEARCH_HITS = [
    WebHit(
        "https://job-boards.greenhouse.io/acme/jobs/1", "Job Application for Senior Backend Engineer at Acme"
    ),
    WebHit("https://jobs.lever.co/globex/abc", "Globex - Backend Developer"),
    WebHit("https://boards.greenhouse.io/initech/jobs/9", "Job Application for Backend Engineer at Initech"),
    WebHit("https://example.com/careers", "A blog post about careers"),
]


def acme_jobs() -> dict[str, Any]:
    def job(id: int, title: str, location: str, hours_ago: float, content: str = "") -> dict[str, Any]:
        return {"id": id, "title": title, "location": {"name": location}, "first_published": iso(hours_ago),
                "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{id}", "company_name": "Acme",
                "content": content}  # fmt: skip

    return {"jobs": [
        job(1, "Senior Backend Engineer", "Bengaluru, India", 3, "&lt;p&gt;Python and FastAPI&lt;/p&gt;"),
        job(2, "Marketing Manager", "Bengaluru", 3),
        job(3, "Backend Engineer", "San Francisco, CA", 3),
        job(4, "Backend Engineer", "Bengaluru", 240),
    ]}  # fmt: skip


def globex_jobs() -> list[dict[str, Any]]:
    created = int((datetime.now(UTC) - timedelta(hours=1)).timestamp() * 1000)
    return [{"id": "abc", "text": "Backend Developer", "hostedUrl": "https://jobs.lever.co/globex/abc",
             "createdAt": created, "categories": {"location": "Remote"},
             "workplaceType": "remote"}]  # fmt: skip


class Web:
    """The internet, as far as these tests are concerned: job boards over HTTP, and an LLM web search
    that finds SEARCH_HITS (`hits = None`: no web search provider configured)."""

    def __init__(self) -> None:
        self.hits: list[WebHit] | None = list(SEARCH_HITS)
        self.requests: list[str] = []
        self.searches: list[tuple[str, list[str]]] = []

    async def web_search(
        self, prompt: str, *, user_id: object, allowed_domains: list[str], purpose: str = "web_search"
    ) -> WebSearchResult:
        self.searches.append((prompt, allowed_domains))
        if self.hits is None:
            raise WebSearchUnavailable("no web search provider is configured")
        return WebSearchResult(hits=list(self.hits), model="fake", searches=1)

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(f"{req.url.host}{req.url.path}")
        if req.url.path == "/v1/boards/acme/jobs":
            return httpx.Response(200, json=acme_jobs())
        if req.url.path == "/v0/postings/globex":
            return httpx.Response(200, json=globex_jobs())
        return httpx.Response(404)


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    w = Web()
    monkeypatch.setattr(career_sites, "http_client", lambda: client(w))
    monkeypatch.setattr(search, "llm", lambda: w)
    return w


QUERY = SearchQuery(
    keywords="Backend Engineer",
    location="Bengaluru",
    max_age_hours=24,
    exclude_companies=("Initech Pvt Ltd",),
)


async def test_search_finds_fitting_jobs_and_skips_excluded_companies(web: Web) -> None:
    found = await CareerSitesSource().search(QUERY)
    assert [(f.company, f.title) for f in found] == [
        ("Globex", "Backend Developer"),
        ("Acme", "Senior Backend Engineer"),
    ]
    acme = found[1]
    assert acme.platform == "career_sites" and acme.external_id == "greenhouse:acme:1"
    assert (
        acme.description == "Python and FastAPI"
        and acme.url == "https://job-boards.greenhouse.io/acme/jobs/1"
    )
    assert acme.raw == {"board": {"ats": "greenhouse", "board": "acme", "company": "Acme"}}
    assert found[0].work_mode == WorkMode.remote  # kept although not in Bengaluru
    # The never-apply company's board was never read.
    assert not any("initech" in r for r in web.requests)
    # The LLM searched once, limited to the hiring systems' domains.
    assert web.searches == [
        ("Backend Engineer jobs in Bengaluru, posted in the last day, on company career sites", ATS_DOMAINS)
    ]


async def test_boards_are_read_once_per_run(web: Web) -> None:
    src = CareerSitesSource()
    await src.search(QUERY)
    await src.search(SearchQuery(keywords="Backend Developer", location="Bengaluru", max_age_hours=24))
    assert web.requests.count("boards-api.greenhouse.io/v1/boards/acme/jobs") == 1


async def test_limited_search_still_checks_remembered_boards(web: Web) -> None:
    web.hits = None
    with pytest.raises(SourceError, match="web search is off: set OPENAI_API_KEY"):
        await CareerSitesSource().search(QUERY)
    found = await CareerSitesSource().search(
        SearchQuery(keywords="Backend Engineer", location="Bengaluru", max_age_hours=24,
                    boards=(Board("greenhouse", "acme", "Acme"),))
    )  # fmt: skip
    assert [f.external_id for f in found] == ["greenhouse:acme:1"]


async def test_details_of_a_board_that_lists_descriptions_needs_no_request(web: Web) -> None:
    details = await CareerSitesSource().details(
        "greenhouse:acme:1", "https://job-boards.greenhouse.io/acme/jobs/1"
    )
    assert details.still_open and web.requests == []


# ---------- finding a company's board from its name ----------


def test_board_ids() -> None:
    from app.services.discovery.career.ats import board_ids

    assert board_ids("Razorpay Software Pvt Ltd") == ["razorpaysoftware", "razorpay-software", "razorpay"]
    assert board_ids("Globex Corporation") == ["globex"]
    assert board_ids("IBM India") == ["ibm"]


async def test_find_boards_checks_the_company_name(web: Web) -> None:
    found = await CareerSitesSource().find_boards(
        ["Acme Technologies", "Globex Corporation", "Globex Analytics", "Nobody"]
    )
    # Greenhouse names the company, so "Acme" matches; Lever doesn't, so only Globex's whole name
    # counts and "Globex Analytics" (whose first word happens to be a Lever board) doesn't.
    assert found == {
        "Acme Technologies": [Board("greenhouse", "acme", "Acme Technologies")],
        "Globex Corporation": [Board("lever", "globex", "Globex Corporation")],
        "Globex Analytics": [],
        "Nobody": [],
    }


@pytest.mark.parametrize(
    ("title", "keep"),
    [
        ("Backend Developer", True),
        ("Senior Software Engineer, Backend", True),
        ("SDE-2 Backend", True),
        ("Staff Engineer - Machine Learning", False),
        ("Software Engineer", False),
        ("Marketing Manager", False),
    ],
)
def test_title_fit(title: str, keep: bool) -> None:
    from app.services.discovery.career.ats import Posting
    from app.services.discovery.sources.career_sites import fits

    q = SearchQuery(keywords="Backend Engineer", location=None, max_age_hours=24)
    assert fits(Posting(id="1", title=title, url="u"), q) is keep
