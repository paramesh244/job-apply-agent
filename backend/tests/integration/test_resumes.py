"""Phase 3 end to end: ask for a tailored resume -> queue -> worker -> checks -> files -> API."""

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, select, update

from app.config import Settings, get_settings
from app.db import session_factory
from app.llm.fake import FakeProvider
from app.llm.service import LLMService
from app.models import Application, Job, LLMCall, ResumeVersion, Task
from app.models.enums import ApplicationStatus, TaskStatus
from app.services.engine import requeue_untailored
from app.services.resume import service, tailor_key
from app.worker import run_one
from tests.unit.test_resume_units import MASTER, ai_plan, overstated

DESC = "Requirements:\n- Python, FastAPI and PostgreSQL\n- Docker\nGood to have:\n- Kubernetes"


@pytest.fixture(autouse=True)
async def _clean_queue() -> None:
    async with session_factory()() as s:
        await s.execute(delete(Task))
        await s.commit()


@pytest.fixture
def ai(monkeypatch: pytest.MonkeyPatch, fake_llm: FakeProvider) -> FakeProvider:
    """Tailor with the fake model: the plan from the unit tests, judged by `overstated`."""
    monkeypatch.setattr(Settings, "effective_resume_tailor", lambda self: "ai")
    monkeypatch.setattr(service, "_llm", lambda: LLMService(fake_llm, session_factory(), get_settings()))

    def judge(req: Any) -> dict[str, Any]:
        import json

        claims = json.loads(req.content[0].text.removeprefix("<claims>\n").removesuffix("\n</claims>"))
        return {"verdicts": overstated(claims)}

    fake_llm.on("tailor", ai_plan())
    fake_llm.on("judge", judge)
    return fake_llm


async def job_for(c: httpx.AsyncClient, status: ApplicationStatus = ApplicationStatus.matched) -> uuid.UUID:
    async with session_factory()() as s:
        job = Job(
            dedupe_key=f"acme|{uuid.uuid4().hex}",
            title="Backend Engineer",
            company="Acme",
            company_norm="acme",
            description=DESC,
            skills=[],
        )
        s.add(job)
        await s.flush()
        app = Application(user_id=uuid.UUID(c.user["id"]), job_id=job.id, status=status, score=82)  # type: ignore[attr-defined]
        s.add(app)
        await s.commit()
        return app.id


async def with_profile(c: httpx.AsyncClient) -> None:
    assert (await c.put("/api/profile", json=MASTER.model_dump(mode="json"))).status_code == 200


async def drain() -> int:
    n = 0
    while n < 20 and await run_one("test-worker"):
        n += 1
    return n


async def test_tailor_end_to_end(user_client: httpx.AsyncClient, ai: FakeProvider) -> None:
    c = user_client
    await with_profile(c)
    app_id = await job_for(c)

    state = (await c.get(f"/api/jobs/{app_id}/resume")).json()
    assert state["resume"] is None and state["pending"] is False and state["can_generate"] is True

    r = await c.post(f"/api/jobs/{app_id}/resume")
    assert r.status_code == 202 and r.json()["pending"] is True
    assert await drain() == 1

    state = (await c.get(f"/api/jobs/{app_id}/resume")).json()
    assert state["pending"] is False and state["error"] is None
    rv = state["resume"]
    assert rv["validation_status"] == "fixed" and rv["plan"]["method"] == "ai" and rv["master_version"] == 1
    assert rv["plan"]["focus"] == "Leads with the API work"
    exp_1 = rv["content"]["experience"][0]
    assert exp_1["company"] == "Initech" and [b["status"] for b in exp_1["bullets"]] == [
        "rewritten",
        "reverted",
        "original",
        "reverted",
    ]
    assert rv["validation_report"]["counts"]["dropped"] == 1
    assert rv["diff"]["skills"]["added_from_bullets"] == ["Docker"]

    async with session_factory()() as s:
        purposes = await s.scalars(select(LLMCall.purpose).where(LLMCall.application_id == app_id))
        assert sorted(purposes) == ["judge", "tailor"]

    job = (await c.get(f"/api/jobs/{app_id}")).json()
    assert job["resume_status"] == "fixed"
    assert "resume.tailored" in [e["type"] for e in job["timeline"]]
    event = next(e for e in job["timeline"] if e["type"] == "resume.tailored")
    assert "2 of 6 bullets reworded" in event["message"] and event["level"] == "warning"

    html = (await c.get(f"/api/resumes/{rv['id']}/html")).json()["html"]
    assert "Jane &lt;Doe&gt;" in html and "Built FastAPI REST APIs handling 1,200 requests per second" in html

    for fmt, magic in (("pdf", b"%PDF-"), ("docx", b"PK")):
        r = await c.get(f"/api/resumes/{rv['id']}/download", params={"format": fmt})
        assert r.status_code == 200, r.text
        assert r.json()["filename"] == f"Jane Doe - Acme.{fmt}"
        f = await c.get(r.json()["url"])
        assert f.status_code == 200 and f.content.startswith(magic)
        assert "attachment" in f.headers["content-disposition"]

    listed = (await c.get("/api/resumes/tailored")).json()
    assert [(x["job_title"], x["company"], x["validation_status"]) for x in listed] == [
        ("Backend Engineer", "Acme", "fixed")
    ]

    # Regenerating keeps the old version as the parent; the list still shows one per job.
    assert (await c.post(f"/api/jobs/{app_id}/resume")).status_code == 202
    assert await drain() == 1
    again = (await c.get(f"/api/jobs/{app_id}/resume")).json()["resume"]
    assert again["id"] != rv["id"] and again["parent_id"] == rv["id"]
    assert [x["id"] for x in (await c.get("/api/resumes/tailored")).json()] == [again["id"]]


async def test_missing_pdf_is_made_on_download(user_client: httpx.AsyncClient) -> None:
    await with_profile(user_client)
    app_id = await job_for(user_client)
    await user_client.post(f"/api/jobs/{app_id}/resume")
    await drain()
    rv = (await user_client.get(f"/api/jobs/{app_id}/resume")).json()["resume"]
    assert rv["plan"]["method"] == "offline" and rv["validation_status"] == "passed"
    async with session_factory()() as s:
        await s.execute(
            update(ResumeVersion).where(ResumeVersion.id == uuid.UUID(rv["id"])).values(pdf_key=None)
        )
        await s.commit()
    r = await user_client.get(f"/api/resumes/{rv['id']}/download", params={"format": "pdf"})
    assert r.status_code == 200
    async with session_factory()() as s:
        assert await s.scalar(select(ResumeVersion.pdf_key).where(ResumeVersion.id == uuid.UUID(rv["id"])))


async def test_cannot_tailor_without_profile_or_for_filtered_jobs(user_client: httpx.AsyncClient) -> None:
    app_id = await job_for(user_client)
    r = await user_client.post(f"/api/jobs/{app_id}/resume")
    assert r.status_code == 409 and "master resume" in r.json()["detail"]
    await with_profile(user_client)
    filtered = await job_for(user_client, ApplicationStatus.filtered_out)
    state = (await user_client.get(f"/api/jobs/{filtered}/resume")).json()
    assert state["can_generate"] is False and "matched jobs" in state["reason"]
    assert (await user_client.post(f"/api/jobs/{filtered}/resume")).status_code == 409


async def test_resumes_are_private(user_client: httpx.AsyncClient, make_client) -> None:
    await with_profile(user_client)
    app_id = await job_for(user_client)
    await user_client.post(f"/api/jobs/{app_id}/resume")
    await drain()
    rv_id = (await user_client.get(f"/api/jobs/{app_id}/resume")).json()["resume"]["id"]
    other = await make_client()
    assert (await other.get(f"/api/jobs/{app_id}/resume")).status_code == 404
    assert (await other.post(f"/api/jobs/{app_id}/resume")).status_code == 404
    for path in ("", "/html", "/download"):
        assert (await other.get(f"/api/resumes/{rv_id}{path}")).status_code == 404
    assert (await other.get("/api/resumes/tailored")).json() == []


async def test_backfill_skips_settled_tailoring(user_client: httpx.AsyncClient) -> None:
    await with_profile(user_client)
    user_id = uuid.UUID(user_client.user["id"])  # type: ignore[attr-defined]
    app_id = await job_for(user_client)
    async with session_factory()() as s:
        assert await requeue_untailored(s, user_id) == 1
        await s.commit()
        # Gave up: not retried every minute.
        await s.execute(
            update(Task).where(Task.dedupe_key == tailor_key(app_id)).values(status=TaskStatus.dead)
        )
        assert await requeue_untailored(s, user_id) == 0
        # Cancelled by Stop: queued again.
        await s.execute(
            update(Task).where(Task.dedupe_key == tailor_key(app_id)).values(status=TaskStatus.cancelled)
        )
        assert await requeue_untailored(s, user_id) == 1
        await s.commit()
