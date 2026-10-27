"""Tailoring switched off: role resumes uploaded on search profiles, and the one each match gets."""

import uuid

import httpx
import pytest
from sqlalchemy import delete, select

from app.db import session_factory
from app.models import Application, Task
from app.services.discovery.sources import use_sources
from tests.integration.test_discovery import drain, ready_user, sources

BACKEND_RESUME = (
    b"Jane Doe\nBackend Engineer\nBuilt REST APIs in Python with FastAPI, PostgreSQL and Docker.\n"
)
AI_RESUME = b"Jane Doe\nAI Engineer\nBuilt LLM apps in Python with LangChain, OpenAI and RAG.\n"


@pytest.fixture(autouse=True)
async def _clean_queue() -> None:
    async with session_factory()() as s:
        await s.execute(delete(Task))
        await s.commit()


async def upload(
    c: httpx.AsyncClient, profile_id: str, data: bytes, name: str = "resume.txt"
) -> httpx.Response:
    return await c.put(
        f"/api/search-profiles/{profile_id}/resume", files={"file": (name, data, "text/plain")}
    )


async def profile_ids(c: httpx.AsyncClient) -> dict[str, str]:
    return {sp["name"]: sp["id"] for sp in (await c.get("/api/search-profiles")).json()}


async def test_tailoring_switch(user_client: httpx.AsyncClient) -> None:
    c = user_client
    assert (await c.get("/api/me/preferences")).json() == {"tailor_resumes": True}
    r = await c.put("/api/me/preferences", json={"tailor_resumes": False})
    assert r.status_code == 200 and r.json() == {"tailor_resumes": False}
    assert (await c.get("/api/me/preferences")).json() == {"tailor_resumes": False}
    events = (await c.get("/api/events", params={"type_prefix": "preferences."})).json()
    assert [e["message"] for e in events] == [
        "Turned off tailored resumes: each match gets the best fit of your uploaded role resumes"
    ]


async def test_upload_replace_download_delete(user_client: httpx.AsyncClient, make_client) -> None:
    c = user_client
    sp = (await c.post("/api/search-profiles", json={"name": "Backend"})).json()
    assert (await c.get("/api/search-profiles/resumes")).json() == []

    r = await upload(c, sp["id"], BACKEND_RESUME, "backend.txt")
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["filename"] == "backend.txt" and first["search_profile_id"] == sp["id"]
    assert set(first["skills"]) >= {"python", "fastapi", "postgresql", "docker", "rest"}

    r = await upload(c, sp["id"], AI_RESUME, "ai.txt")
    replaced = r.json()
    assert replaced["id"] == first["id"] and replaced["filename"] == "ai.txt"
    assert [x["filename"] for x in (await c.get("/api/search-profiles/resumes")).json()] == ["ai.txt"]

    url = (await c.get(f"/api/search-profiles/{sp['id']}/resume/url")).json()
    assert url["filename"] == "ai.txt"
    f = await c.get(url["url"].removeprefix("http://testserver"))
    assert f.status_code == 200 and f.content == AI_RESUME

    other = await make_client()
    assert (await other.get(f"/api/search-profiles/{sp['id']}/resume/url")).status_code == 404
    assert (await upload(other, sp["id"], BACKEND_RESUME)).status_code == 404
    assert (await other.get("/api/search-profiles/resumes")).json() == []

    assert (await upload(c, sp["id"], b"\x89PNG not a resume", "photo.png")).status_code == 415
    assert (await upload(c, sp["id"], b"too short", "x.txt")).status_code == 422

    assert (await c.delete(f"/api/search-profiles/{sp['id']}/resume")).status_code == 204
    assert (await c.get(f"/api/search-profiles/{sp['id']}/resume/url")).status_code == 404
    assert (await c.get("/api/search-profiles/resumes")).json() == []


async def test_deleting_a_profile_deletes_its_resume(user_client: httpx.AsyncClient) -> None:
    c = user_client
    sp = (await c.post("/api/search-profiles", json={"name": "Backend"})).json()
    assert (await upload(c, sp["id"], BACKEND_RESUME)).status_code == 200
    assert (await c.delete(f"/api/search-profiles/{sp['id']}")).status_code == 204
    assert (await c.get("/api/search-profiles/resumes")).json() == []


async def test_match_gets_best_role_resume_instead_of_tailoring(user_client: httpx.AsyncClient) -> None:
    c = user_client
    await ready_user(c)
    # A second kind of role. Indeed isn't switched on, so it doesn't search; its resume still competes.
    ai = {
        "name": "Python AI",
        "titles": ["AI Engineer"],
        "must_have_skills": ["Python", "LLM"],
        "platforms": ["indeed"],
    }
    assert (await c.post("/api/search-profiles", json=ai)).status_code == 201
    ids = await profile_ids(c)
    assert (await upload(c, ids["Backend BLR"], BACKEND_RESUME, "backend.txt")).status_code == 200
    assert (await upload(c, ids["Python AI"], AI_RESUME, "ai.txt")).status_code == 200
    assert (await c.put("/api/me/preferences", json={"tailor_resumes": False})).status_code == 200

    with use_sources(sources()):
        assert (await c.post("/api/agent/start")).status_code == 200
        await drain()

    matched = (await c.get("/api/jobs")).json()["items"]
    assert [j["company"] for j in matched] == ["Acme"]
    job_id = matched[0]["id"]
    detail = (await c.get(f"/api/jobs/{job_id}")).json()
    assert [e["type"] for e in detail["timeline"]] == ["job.matched", "resume.chosen"]
    assert detail["timeline"][1]["message"].startswith(
        'Chose your Backend BLR resume (backend.txt) for "Backend Engineer" at Acme: it has 4 of the 4'
    )
    async with session_factory()() as s:
        assert not (await s.scalars(select(Task).where(Task.kind == "tailor"))).all()
        app = await s.get(Application, uuid.UUID(job_id))
        assert app is not None and app.role_resume_id is not None and app.resume_version_id is None

    state = (await c.get(f"/api/jobs/{job_id}/resume")).json()
    assert state["tailoring"] is False and state["resume"] is None
    assert state["chosen"]["filename"] == "backend.txt" and state["chosen"]["search_profile"] == "Backend BLR"

    # Switched back on, the job page says so and the next run tailors untailored matches.
    assert (await c.put("/api/me/preferences", json={"tailor_resumes": True})).status_code == 200
    state = (await c.get(f"/api/jobs/{job_id}/resume")).json()
    assert state["tailoring"] is True and state["chosen"] is None


async def test_no_role_resumes_falls_back_to_master(user_client: httpx.AsyncClient) -> None:
    c = user_client
    await ready_user(c)
    assert (await c.put("/api/me/preferences", json={"tailor_resumes": False})).status_code == 200
    with use_sources(sources()):
        assert (await c.post("/api/agent/start")).status_code == 200
        await drain()
    job_id = (await c.get("/api/jobs")).json()["items"][0]["id"]
    detail = (await c.get(f"/api/jobs/{job_id}")).json()
    chosen = detail["timeline"][-1]
    assert chosen["type"] == "resume.chosen" and chosen["level"] == "warning"
    assert "will use your master resume as uploaded" in chosen["message"]
    state = (await c.get(f"/api/jobs/{job_id}/resume")).json()
    assert state["chosen"] == {
        "id": None,
        "filename": None,
        "search_profile_id": None,
        "search_profile": None,
        "reason": None,
    }
