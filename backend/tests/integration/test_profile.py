import httpx
import pytest
from sqlalchemy import update

from app.db import session_factory
from app.llm.fake import FakeProvider
from app.models import User
from app.services.profile.schema import ParsedResume, PExperience, PSkill

RESUME_TXT = (
    b"Jane Doe\nSenior Engineer at Acme Corp (2019-03 - Present)\n"
    b"- Built a Python ETL pipeline processing 2M records/day\n"
    b"- Led migration to Kubernetes\nSkills: Python, Kubernetes, PostgreSQL\n"
)


def _parsed() -> ParsedResume:
    return ParsedResume(
        summary="Backend engineer",
        experience=[
            PExperience(
                company="Acme Corp",
                title="Senior Engineer",
                start="2019-03",
                current=True,
                bullets=["Built a Python ETL pipeline processing 2M records/day", "Led migration to Kubernetes"],
                skills=["Python", "Kubernetes"],
            )
        ],
        skills=[PSkill(name="Python"), PSkill(name="Kubernetes"), PSkill(name="PostgreSQL")],
    )


@pytest.fixture(autouse=True)
def _fake_parse(fake_llm: FakeProvider) -> None:
    fake_llm.on("parse_resume", _parsed())


async def _upload(c: httpx.AsyncClient, name: str = "resume.txt", data: bytes = RESUME_TXT) -> httpx.Response:
    return await c.post("/api/profile/upload", files={"file": (name, data, "text/plain")})


async def test_no_profile_initially(user_client: httpx.AsyncClient) -> None:
    assert (await user_client.get("/api/profile")).status_code == 404


async def test_upload_parses_and_assigns_ids(user_client: httpx.AsyncClient, fake_llm: FakeProvider) -> None:
    r = await _upload(user_client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] == 1
    exp = body["data"]["experience"][0]
    assert exp["id"] == "exp_1"
    assert [b["id"] for b in exp["bullets"]] == ["exp_1.b1", "exp_1.b2"]
    # The resume text reached the model inside the user content, not the cached system prompt.
    _, req = fake_llm.calls[-1]
    assert req.purpose == "parse_resume" and "Acme Corp" in req.content[0].text

    usage = (await user_client.get("/api/me/usage")).json()
    assert usage["calls_this_month"] == 1 and usage["month_spend_usd"] > 0


async def test_edit_creates_version_and_preserves_ids(user_client: httpx.AsyncClient) -> None:
    data = (await _upload(user_client)).json()["data"]
    data["experience"][0]["bullets"].append({"text": "Mentored 3 engineers"})
    data["experience"].append({"company": "Globex", "title": "Intern"})
    r = await user_client.put("/api/profile", json=data)
    assert r.status_code == 200, r.text
    v2 = r.json()
    assert v2["version"] == 2
    assert [b["id"] for b in v2["data"]["experience"][0]["bullets"]] == ["exp_1.b1", "exp_1.b2", "exp_1.b3"]
    assert v2["data"]["experience"][1]["id"] == "exp_2"
    versions = (await user_client.get("/api/profile/versions")).json()
    assert [(v["version"], v["is_current"]) for v in versions] == [(2, True), (1, False)]


async def test_reupload_never_reuses_old_ids(user_client: httpx.AsyncClient) -> None:
    await _upload(user_client)
    second = (await _upload(user_client)).json()
    assert second["version"] == 2
    assert second["data"]["experience"][0]["id"] == "exp_2"


async def test_source_file_download(user_client: httpx.AsyncClient, make_client) -> None:
    await _upload(user_client)
    url = (await user_client.get("/api/profile/source-url")).json()["url"]
    r = await user_client.get(url)
    assert r.status_code == 200 and r.content == RESUME_TXT
    assert r.headers["content-security-policy"] == "sandbox"
    # Another user can't use the link, and tampering breaks the signature.
    other = await make_client()
    assert (await other.get(url)).status_code == 403
    assert (await user_client.get(url.replace("sig=", "sig=0"))).status_code == 403


async def test_rejects_unsupported_file(user_client: httpx.AsyncClient) -> None:
    r = await _upload(user_client, "resume.pdf", b"MZ\x90\x00 definitely not a pdf")
    assert r.status_code == 415


async def test_budget_exceeded(user_client: httpx.AsyncClient) -> None:
    async with session_factory()() as s:
        await s.execute(update(User).where(User.email == user_client.user["email"]).values(monthly_llm_budget_usd=0))
        await s.commit()
    r = await _upload(user_client)
    assert r.status_code == 402


async def test_profiles_are_isolated_between_users(user_client: httpx.AsyncClient, make_client) -> None:
    await _upload(user_client)
    other = await make_client()
    assert (await other.get("/api/profile")).status_code == 404


OFFLINE_RESUME = b"""Jane Doe
Pune | jane@example.com | +91 98765 43210

EXPERIENCE
Senior Engineer - Acme Corp, Pune          Mar 2019 - Present
- Built a Python ETL pipeline processing 2M records/day.
- Led the migration to Kubernetes.

SKILLS
Languages: Python, SQL
Infrastructure: Kubernetes, PostgreSQL

EDUCATION
B.E. in Computer Engineering          2014 - 2018
Pune University
"""


@pytest.fixture
def offline_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "resume_reader", "offline")


async def test_offline_upload_extracts_without_ai(
    user_client: httpx.AsyncClient, fake_llm: FakeProvider, offline_reader: None
) -> None:
    calls_before = len(fake_llm.calls)
    r = await _upload(user_client, data=OFFLINE_RESUME)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["read_with"] == "offline"
    data = body["data"]
    assert data["contact"]["name"] == "Jane Doe" and data["contact"]["email"] == "jane@example.com"
    (exp,) = data["experience"]
    assert (exp["id"], exp["title"], exp["company"], exp["start"], exp["current"]) == (
        "exp_1", "Senior Engineer", "Acme Corp", "2019-03", True)
    assert [b["id"] for b in exp["bullets"]] == ["exp_1.b1", "exp_1.b2"]
    assert [s["name"] for s in data["skills"]] == ["Python", "SQL", "Kubernetes", "PostgreSQL"]
    assert data["education"][0]["institution"] == "Pune University"
    assert len(fake_llm.calls) == calls_before  # no AI call, so no cost

    # Later reads don't claim to know how the file was read.
    assert (await user_client.get("/api/profile")).json()["read_with"] is None
    (event,) = (await user_client.get("/api/events", params={"type_prefix": "profile."})).json()
    assert "offline (no AI)" in event["message"] and "1 role, 4 skills" in event["message"]


async def test_offline_upload_needs_text(user_client: httpx.AsyncClient, offline_reader: None) -> None:
    r = await _upload(user_client, data=b"Jane Doe\n")
    assert r.status_code == 422 and "couldn't find any text" in r.json()["detail"]
