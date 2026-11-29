"""Career sites end to end: switch on without signing in -> agent -> web search -> company boards ->
jobs, with never-apply companies skipped and fitting boards remembered for later runs."""

import uuid

import httpx
import pytest
from sqlalchemy import delete, select

from app.db import session_factory
from app.models import Application, CareerBoard, CareerProbe, Job, JobPosting, Task
from app.models.enums import ApplicationStatus, Platform
from app.services.discovery import pipeline
from app.services.discovery.career import search
from app.services.discovery.parse import norm_company
from app.services.discovery.sources import career_sites, use_sources
from app.services.discovery.sources.career_sites import CareerSitesSource
from tests.integration.test_discovery import drain
from tests.unit.test_career_sites import Web, client


@pytest.fixture(autouse=True)
async def _clean() -> None:
    async with session_factory()() as s:
        await s.execute(delete(Task))
        await s.execute(delete(CareerBoard))
        await s.execute(delete(CareerProbe))
        await s.commit()


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "QUERY_DELAY", (0, 0))
    monkeypatch.setattr(pipeline, "DETAIL_GAP_S", 0)
    # Other tests leave jobs behind; look up only the companies a test sets up.
    monkeypatch.setattr(pipeline, "CAREER_PROBES_PER_RUN", 0)


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    w = Web()
    monkeypatch.setattr(career_sites, "http_client", lambda: client(w))
    monkeypatch.setattr(search, "llm", lambda: w)
    return w


async def setup(c: httpx.AsyncClient) -> None:
    profile = {
        "contact": {"name": "Jane", "location": "Bengaluru"},
        "skills": [{"name": "Python"}, {"name": "FastAPI"}],
        "total_years_experience": 3,
    }
    assert (await c.put("/api/profile", json=profile)).status_code == 200
    sp = {
        "name": "Backend BLR",
        "titles": ["Backend Engineer"],
        "locations": ["Bengaluru"],
        # Career sites aren't ticked here: once switched on, every profile uses them.
        "platforms": ["naukri"],
        "company_blacklist": ["Initech"],
        "score_threshold": 50,
    }
    assert (await c.post("/api/search-profiles", json=sp)).status_code == 201
    window = {"discover_every_min": 60, "timezone": "Asia/Kolkata", "window_start": "00:00",
              "window_end": "24:00", "window_days": [0, 1, 2, 3, 4, 5, 6]}  # fmt: skip
    assert (await c.put("/api/agent/settings", json=window)).status_code == 200


async def test_switch_on_without_signing_in(user_client: httpx.AsyncClient) -> None:
    c = user_client
    sites = next(p for p in (await c.get("/api/platforms")).json()["platforms"] if p["id"] == "career_sites")
    assert sites["needs_session"] is False and sites["searchable"] is True and sites["enabled"] is False
    r = await c.patch("/api/platforms/career_sites", json={"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True
    r = await c.put("/api/platforms/career_sites/session", json={"content": "[]"})
    assert r.status_code == 409 and "don't need signing in" in r.json()["detail"]
    assert (await c.post("/api/platforms/career_sites/login-window")).status_code == 409


async def test_agent_searches_career_sites(user_client: httpx.AsyncClient, web: Web) -> None:
    c = user_client
    await setup(c)
    assert (await c.patch("/api/platforms/career_sites", json={"enabled": True})).status_code == 200
    src = CareerSitesSource()
    with use_sources({"career_sites": src}):
        r = await c.post("/api/agent/start")
        assert r.status_code == 200, r.text
        assert r.json()["searching"] == ["Career sites"]
        await drain()

    jobs = (await c.get("/api/jobs", params={"status": "all"})).json()["items"]
    assert sorted((j["company"], j["title"], j["platform"]) for j in jobs) == [
        ("Acme", "Senior Backend Engineer", "career_sites"),
        ("Globex", "Backend Developer", "career_sites"),
    ]
    acme = next(j for j in jobs if j["company"] == "Acme")
    assert acme["status"] == "matched", acme
    assert acme["url"] == "https://job-boards.greenhouse.io/acme/jobs/1"
    assert not any("initech" in r for r in web.requests)

    events = (await c.get("/api/events", params={"type_prefix": "discovery."})).json()
    assert [e["message"] for e in events] == [
        "Career sites search for 'Backend BLR': 2 jobs found, 2 new, 2 to check"
    ]
    async with session_factory()() as s:
        boards = (await s.execute(select(CareerBoard.ats, CareerBoard.board, CareerBoard.company))).all()
    assert sorted(boards) == [("greenhouse", "acme", "Acme"), ("lever", "globex", "Globex")]

    # Next run there's no web search, but the remembered boards are still checked.
    web.hits = None
    with use_sources({"career_sites": CareerSitesSource()}):
        assert (await c.post("/api/agent/run-now")).status_code == 200
        await drain()
    events = (await c.get("/api/events", params={"type_prefix": "discovery."})).json()
    assert events[0]["message"] == "Career sites search for 'Backend BLR': 2 jobs found, 0 new"


async def test_finds_boards_of_companies_seen_elsewhere(
    user_client: httpx.AsyncClient, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = user_client
    await setup(c)
    assert (await c.patch("/api/platforms/career_sites", json={"enabled": True})).status_code == 200
    monkeypatch.setattr(pipeline, "CAREER_PROBES_PER_RUN", 1)
    web.hits = None  # no web search: only the lookup finds boards
    # A company the agent saw hiring on LinkedIn for this user.
    async with session_factory()() as s:
        name = "Globex Corporation"
        job = Job(dedupe_key=f"globex|{uuid.uuid4().hex}", title="Data Engineer", company=name,
                  company_norm=norm_company(name), skills=[])  # fmt: skip
        s.add(job)
        await s.flush()
        posting = JobPosting(job_id=job.id, platform=Platform.linkedin, external_id=uuid.uuid4().hex,
                             source_url="https://example.com", raw={})  # fmt: skip
        s.add(posting)
        await s.flush()
        user_id = uuid.UUID(c.user["id"])  # type: ignore[attr-defined]
        s.add(
            Application(
                user_id=user_id, job_id=job.id, posting_id=posting.id, status=ApplicationStatus.skipped
            )
        )
        await s.commit()

    with use_sources({"career_sites": CareerSitesSource()}):
        assert (await c.post("/api/agent/run-now")).status_code == 200
        await drain()

    jobs = (await c.get("/api/jobs", params={"status": "all"})).json()["items"]
    # Same job as an earlier test's "Globex" one, so it may be stored under either spelling.
    assert any(
        norm_company(j["company"]) == "globex"
        and j["title"] == "Backend Developer"
        and j["platform"] == "career_sites"
        for j in jobs
    )
    events = (await c.get("/api/events", params={"type_prefix": "discovery."})).json()
    assert events[0]["message"].endswith("; found the job boards of 1 more company")
    async with session_factory()() as s:
        probe = await s.get(CareerProbe, "globex")
        assert probe is not None and probe.boards_found == 1
        assert (await s.scalar(select(CareerBoard.company).where(CareerBoard.board == "globex"))) == (
            "Globex Corporation"
        )
