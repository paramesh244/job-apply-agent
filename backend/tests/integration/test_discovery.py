"""Phase 2 end to end: agent API -> queue -> worker -> discovery pipeline, with fake job sources."""

import json
import time
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, select, update

from app.db import session_factory
from app.models import Task
from app.models.enums import TaskStatus
from app.services import queue
from app.services.discovery import pipeline
from app.services.discovery.sources import use_sources
from app.services.discovery.types import Applicants, Details, Found, SearchQuery, SourceError
from app.services.engine import set_action
from app.worker import run_one

DESC_GOOD = """About the role
Requirements:
- 2-5 years of experience building APIs in Python with FastAPI
- PostgreSQL and Docker
Good to have:
- Kubernetes
"""


class FakeSource:
    def __init__(
        self,
        platform: str,
        found: list[Found],
        details: dict[str, Details] | None = None,
        fail: str | None = None,
    ) -> None:
        self.platform = platform
        self.found = found
        self.detail_map = details or {}
        self.fail = fail
        self.queries: list[SearchQuery] = []
        self.detail_calls: list[str] = []

    async def search(self, query: SearchQuery) -> list[Found]:
        self.queries.append(query)
        if self.fail:
            raise SourceError(self.fail)
        return list(self.found)

    async def details(self, external_id: str, url: str) -> Details:
        self.detail_calls.append(external_id)
        return self.detail_map.get(external_id, Details())


def found(platform: str, ext: str, title: str, company: str, location: str, age_h: float) -> Found:
    return Found(
        platform=platform,
        external_id=ext,
        title=title,
        company=company,
        location=location,
        url=f"https://example.com/{platform}/{ext}",
        age_min_h=age_h,
        age_max_h=age_h + 1,
        posted_text=f"{int(age_h)} hours ago",
    )


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "QUERY_DELAY", (0, 0))
    monkeypatch.setattr(pipeline, "DETAIL_GAP_S", 0)


@pytest.fixture(autouse=True)
async def _clean_queue() -> None:
    # The worker claims any user's task, so start every test with an empty queue.
    async with session_factory()() as s:
        await s.execute(delete(Task))
        await s.commit()


async def drain(limit: int = 50) -> int:
    n = 0
    while n < limit and await run_one("test-worker"):
        n += 1
    return n


async def ready_user(c: httpx.AsyncClient, platforms: tuple[str, ...] = ("linkedin", "naukri")) -> None:
    profile = {
        "contact": {"name": "Jane", "location": "Bengaluru"},
        "skills": [{"name": "Python"}, {"name": "FastAPI"}, {"name": "PostgreSQL"}, {"name": "Docker"}],
        "experience": [
            {"title": "Backend Engineer", "company": "Initech", "current": True, "skills": ["Redis"]}
        ],
        "total_years_experience": 3,
    }
    assert (await c.put("/api/profile", json=profile)).status_code == 200
    sp = {
        "name": "Backend BLR",
        "titles": ["Backend Engineer"],
        "locations": ["Bengaluru"],
        "platforms": list(platforms),
        "score_threshold": 60,
        "max_applicants": 10,
    }
    assert (await c.post("/api/search-profiles", json=sp)).status_code == 201
    cookies = {"linkedin": "li_at", "naukri": "nauk_at", "indeed": "CTK"}
    for p in platforms:
        cookie = [
            {"name": cookies[p], "value": "x", "domain": f".{p}.com", "expirationDate": time.time() + 9999}
        ]
        assert (
            await c.put(f"/api/platforms/{p}/session", json={"content": json.dumps(cookie)})
        ).status_code == 200
        assert (await c.patch(f"/api/platforms/{p}", json={"enabled": True})).status_code == 200
    # Run all day, so the test doesn't depend on the time it runs at.
    window = {
        "discover_every_min": 60,
        "timezone": "Asia/Kolkata",
        "window_start": "00:00",
        "window_end": "24:00",
        "window_days": [0, 1, 2, 3, 4, 5, 6],
    }
    assert (await c.put("/api/agent/settings", json=window)).status_code == 200


def sources() -> dict[str, Any]:
    linkedin = FakeSource(
        "linkedin",
        [
            found("linkedin", "1", "Backend Engineer", "Acme", "Bengaluru, Karnataka, India", 2),
            found("linkedin", "2", "Backend Developer", "OldCo", "Bengaluru", 30),
            found("linkedin", "3", "Backend Engineer", "FarCo", "Mumbai, Maharashtra, India", 3),
            found("linkedin", "4", "Backend Engineer", "BusyCo", "Bengaluru", 2),
            found("linkedin", "5", "Marketing Manager", "ShopCo", "Bengaluru", 1),
        ],
        {
            "1": Details(description=DESC_GOOD, applicants=Applicants(5, 5, "5 applicants")),
            "4": Details(description=DESC_GOOD, applicants=Applicants(201, None, "Over 200 applicants")),
            "5": Details(
                description="Requirements:\nSEO, Excel and campaign planning\n3+ years in marketing",
                applicants=Applicants(3, 3, "3 applicants"),
            ),
        },
    )
    # The same Acme job on Naukri: it must merge into the existing job, not become a second one.
    naukri = FakeSource("naukri", [found("naukri", "n1", "Backend Engineer", "Acme Pvt Ltd", "Bengaluru", 2)])
    return {"linkedin": linkedin, "naukri": naukri, "indeed": FakeSource("indeed", [])}


async def test_start_needs_setup(user_client: httpx.AsyncClient) -> None:
    agent = (await user_client.get("/api/agent")).json()
    assert agent["state"] == "stopped" and {p["key"] for p in agent["problems"]} == {
        "resume",
        "search_profile",
        "platform",
    }
    r = await user_client.post("/api/agent/start")
    assert r.status_code == 409 and "Upload your master resume" in r.json()["detail"]


async def test_discovery_end_to_end(user_client: httpx.AsyncClient) -> None:
    await ready_user(user_client)
    srcs = sources()
    with use_sources(srcs):
        r = await user_client.post("/api/agent/start")
        assert r.status_code == 200, r.text
        agent = r.json()
        assert agent["state"] == "running" and agent["problems"] == []
        assert agent["queue"]["queued"] == 2  # one search per platform, queued right away
        await drain()

    linkedin = srcs["linkedin"]
    assert [q.keywords for q in linkedin.queries] == ["Backend Engineer"]
    assert linkedin.queries[0].location == "Bengaluru" and linkedin.queries[0].max_age_hours == 24
    # Only jobs that passed the cheap filters had their page opened.
    assert sorted(linkedin.detail_calls) == ["1", "4", "5"]

    jobs = (await user_client.get("/api/jobs", params={"status": "all"})).json()
    assert jobs["counts"] == {"matched": 1, "skipped": 1, "filtered_out": 3}
    by_company = {j["company"]: j for j in jobs["items"]}
    assert set(by_company) == {"Acme", "OldCo", "FarCo", "BusyCo", "ShopCo"}  # Naukri's Acme merged in
    assert by_company["Acme"]["status"] == "matched" and by_company["Acme"]["score"] >= 80
    assert by_company["OldCo"]["filter_reason"].startswith("Posted 30 h ago")
    assert by_company["FarCo"]["filter_reason"].startswith("Located in Mumbai")
    assert by_company["BusyCo"]["filter_reason"] == "Over 200 applicants; your limit is 10"
    assert by_company["ShopCo"]["status"] == "skipped" and by_company["ShopCo"]["score"] < 60

    matched = (await user_client.get("/api/jobs")).json()
    assert [j["company"] for j in matched["items"]] == ["Acme"]
    detail = (await user_client.get(f"/api/jobs/{by_company['Acme']['id']}")).json()
    assert sorted(p["platform"] for p in detail["postings"]) == ["linkedin", "naukri"]
    assert set(detail["required_skills"]) >= {"python", "fastapi", "postgresql", "docker"}
    assert detail["nice_skills"] == ["kubernetes"]
    assert set(detail["your_skills"]) == {"python", "fastapi", "postgresql", "docker"}
    assert detail["score_breakdown"]["experience"]["note"] == "Needs 2-5 years; you have 3"
    assert detail["applicants_text"] == "5 applicants"
    # A match is tailored right away (offline here: no AI key in tests).
    assert [e["type"] for e in detail["timeline"]] == ["job.matched", "resume.tailored"]
    assert detail["resume_status"] == "passed"

    events = (await user_client.get("/api/events", params={"type_prefix": "discovery."})).json()
    messages = sorted(e["message"] for e in events)
    assert messages[0].startswith("LinkedIn search for 'Backend BLR': 5 jobs found, 5 new, 2 filtered out")
    assert messages[1] == "Naukri search for 'Backend BLR': 1 jobs found, 0 new"

    # A second run soon after finds nothing due: the interval hasn't passed.
    async with session_factory()() as s:
        from app.services.engine import enqueue_discovery

        assert await enqueue_discovery(s, uuid.UUID(user_client.user["id"]), only_due=True) == 0  # type: ignore[attr-defined]


async def test_pause_holds_tasks_and_run_now_ignores_it(user_client: httpx.AsyncClient) -> None:
    await ready_user(user_client, ("linkedin",))
    srcs = sources()
    with use_sources(srcs):
        await user_client.post("/api/agent/start")
        await user_client.post("/api/agent/pause")
        assert await drain() == 0  # paused: queued work waits
        assert (await user_client.get("/api/agent")).json()["queue"]["queued"] == 1

        r = await user_client.post("/api/agent/stop")
        assert r.json()["queue"]["queued"] == 0  # stop cancels it

        r = await user_client.post("/api/agent/run-now")  # works while stopped
        assert r.status_code == 200 and r.json()["queue"]["queued"] == 1
        await drain()
    counts = (await user_client.get("/api/jobs", params={"status": "all"})).json()["counts"]
    assert counts["matched"] == 1


async def test_stop_mid_check_then_search_again_finishes_the_checks(user_client: httpx.AsyncClient) -> None:
    await ready_user(user_client, ("linkedin",))
    srcs = sources()
    with use_sources(srcs):
        await user_client.post("/api/agent/run-now")
        assert await run_one("test-worker")  # the search only: its checks are now queued
        assert (await user_client.get("/api/jobs", params={"status": "discovered"})).json()["total"] == 3
        await user_client.post("/api/agent/stop")  # cancels the queued checks
        await user_client.post("/api/agent/run-now")  # searching again re-queues them
        await drain()
    counts = (await user_client.get("/api/jobs", params={"status": "all"})).json()["counts"]
    assert "discovered" not in counts and counts["matched"] == 1


async def test_stop_searching_cancels_waiting_and_running_steps(user_client: httpx.AsyncClient) -> None:
    await ready_user(user_client, ("linkedin", "naukri"))
    srcs = sources()
    user_id = uuid.UUID(user_client.user["id"])  # type: ignore[attr-defined]
    with use_sources(srcs):
        await user_client.post("/api/agent/run-now")
        async with session_factory()() as s:
            running = await queue.claim(s, "w1")  # a worker has started the first search
            assert running is not None
            await set_action(s, user_id, "Searching LinkedIn")
        r = await user_client.post("/api/agent/cancel")
        assert r.status_code == 200
        assert r.json()["queue"]["queued"] == 0 and r.json()["queue"]["running"] == 0
        assert r.json()["queue"]["cancelled"] == 2

        # The running search notices at its next check and stops without storing anything.
        with pytest.raises(queue.TaskCancelled):
            await pipeline.run_discover(session_factory(), running)
        assert await drain() == 0
        async with session_factory()() as s:
            await queue.complete(s, running.id)  # a late "done" doesn't undo the cancel
            assert (await s.get(Task, running.id, populate_existing=True)).status == TaskStatus.cancelled  # type: ignore[union-attr]
            # The scheduler still sees the cancelled searches as this hour's runs.
            from app.services.engine import enqueue_discovery

            assert await enqueue_discovery(s, user_id, only_due=True) == 0
    assert (await user_client.get("/api/jobs", params={"status": "all"})).json()["total"] == 0
    events = (await user_client.get("/api/events", params={"type_prefix": "agent.cancelled"})).json()
    assert events[0]["message"] == "Stopped searching (2 steps cancelled)."

    with use_sources(srcs):  # searching again works straight away
        assert (await user_client.post("/api/agent/run-now")).json()["queue"]["queued"] == 2


async def test_failed_search_retries_then_dies(user_client: httpx.AsyncClient) -> None:
    await ready_user(user_client, ("linkedin",))
    broken = {"linkedin": FakeSource("linkedin", [], fail="LinkedIn is limiting requests right now.")}
    with use_sources(broken):
        await user_client.post("/api/agent/start")
        await drain()
        async with session_factory()() as s:
            task = await s.scalar(select(Task).where(Task.kind == "discover"))
            assert task is not None and task.status == TaskStatus.failed and task.attempts == 1
            assert "limiting requests" in (task.last_error or "")
            # Make the retries due now and run them out.
            for _ in range(task.max_attempts):
                await s.execute(update(Task).where(Task.id == task.id).values(run_after=task.created_at))
                await s.commit()
                await drain()
            await s.refresh(task)
            assert task.status == TaskStatus.dead
    events = (await user_client.get("/api/events", params={"type_prefix": "discovery.failed"})).json()
    assert events and events[0]["level"] == "warning"


async def test_queue_dedupes_and_reclaims_expired_leases(user_client: httpx.AsyncClient) -> None:
    user_id = uuid.UUID(user_client.user["id"])  # type: ignore[attr-defined]
    async with session_factory()() as s:
        first = await queue.enqueue(s, kind="noop", user_id=user_id, dedupe_key="k1", manual=True)
        again = await queue.enqueue(s, kind="noop", user_id=user_id, dedupe_key="k1", manual=True)
        await s.commit()
        assert first is not None and again is None

        task = await queue.claim(s, "w1")
        assert task is not None and task.id == first and task.attempts == 1
        assert await queue.claim(s, "w2") is None  # leased to w1

        # w1 dies: once the lease expires another worker takes it over.
        await s.execute(update(Task).where(Task.id == first).values(lease_until=task.created_at))
        await s.commit()
        retaken = await queue.claim(s, "w2")
        assert (
            retaken is not None
            and retaken.id == first
            and retaken.locked_by == "w2"
            and retaken.attempts == 2
        )
