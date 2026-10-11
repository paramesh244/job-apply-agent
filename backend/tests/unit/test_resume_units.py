"""Phase 3 units: claim checks, offline tailoring, assembly with reverts, diffs and rendering."""

import io
import json
import uuid
from typing import Any

import pytest

from app.llm import BudgetExceeded
from app.llm.provider import LLMRequest, LLMResult
from app.services.profile.schema import MasterProfileData
from app.services.resume.assemble import verify
from app.services.resume.claims import ClaimChecker, build_vocab, skill_backed
from app.services.resume.diff import build_diff, word_ops
from app.services.resume.model import PlanBullet, PlanEntry, TailorPlan, TSkill, Verdict
from app.services.resume.offline import JobInfo, offline_plan
from app.services.resume.render import RenderError, dates, file_name, html_to_pdf, render_docx, render_html
from app.services.resume.tailor import tailor, vocab_for

MASTER = MasterProfileData.model_validate(
    {
        "contact": {"name": "Jane <Doe>", "email": "jane@example.com", "location": "Pune"},
        "summary": "Backend engineer building Python services.",
        "skills": [
            {"name": "Python", "category": "Languages"},
            {"name": "FastAPI", "category": "Frameworks"},
            {"name": "PostgreSQL", "category": "Databases"},
            {"name": "React", "category": "Frameworks"},
            {"name": "Excel"},
        ],
        "experience": [
            {
                "id": "exp_1",
                "company": "Initech",
                "title": "Backend Engineer",
                "start": "2022-01",
                "current": True,
                "bullets": [
                    {
                        "id": "exp_1.b1",
                        "text": "Built REST APIs in FastAPI serving 1,200 requests per second",
                    },
                    {"id": "exp_1.b2", "text": "Reduced p99 latency by 40% by adding Redis caching"},
                    {"id": "exp_1.b3", "text": "Organised the team's weekly demo sessions"},
                    {"id": "exp_1.b4", "text": "Containerised services with Docker"},
                ],
            },
            {
                "id": "exp_2",
                "company": "Globex",
                "title": "Frontend Developer",
                "start": "2020-06",
                "end": "2021-12",
                "bullets": [{"id": "exp_2.b1", "text": "Built React dashboards for 3 internal teams"}],
            },
        ],
        "projects": [
            {
                "id": "proj_1",
                "name": "Pastebin clone",
                "bullets": [{"id": "proj_1.b1", "text": "Wrote a FastAPI and PostgreSQL pastebin"}],
            },
            {
                "id": "proj_2",
                "name": "Recipe app",
                "bullets": [{"id": "proj_2.b1", "text": "Made an Android recipe app in Kotlin"}],
            },
        ],
        "education": [
            {
                "id": "edu_1",
                "institution": "State University",
                "degree": "B.Tech",
                "field": "CS",
                "end": "2020",
            }
        ],
        "total_years_experience": 4,
    }
)
JOB = JobInfo(
    title="Backend Engineer",
    company="Acme",
    description="Requirements:\n- Python, FastAPI, PostgreSQL\n- Docker\nGood to have:\n- Kubernetes",
    required=["python", "fastapi", "postgresql", "docker"],
    nice=["kubernetes"],
)


def ai_plan() -> TailorPlan:
    return TailorPlan(
        focus="Leads with the API work",
        section_order=["summary", "skills", "experience", "projects", "education", "certifications"],
        summary="Backend engineer who builds Python and FastAPI services.",
        summary_source_ids=["summary", "exp_1.b1"],
        skills=["FastAPI", "python", "Docker", "Kubernetes"],
        experience=[
            PlanEntry(
                id="exp_1",
                bullets=[
                    # good rewording
                    PlanBullet(
                        text="Built FastAPI REST APIs handling 1,200 requests per second",
                        source_ids=["exp_1.b1"],
                    ),
                    # changed number: reverted to the master bullet
                    PlanBullet(text="Cut p99 latency by 60% with Redis caching", source_ids=["exp_1.b2"]),
                    # borrows a bullet from another role: dropped
                    PlanBullet(text="Built React dashboards", source_ids=["exp_2.b1"]),
                    # unchanged
                    PlanBullet(text="Containerised services with Docker", source_ids=["exp_1.b4"]),
                    # passes the rules, but the judge says it overstates: reverted
                    PlanBullet(text="Owned the team's demo programme", source_ids=["exp_1.b3"]),
                ],
            ),
            # exp_2 left out: filled in with its own bullets
        ],
        projects=[
            PlanEntry(
                id="proj_1",
                bullets=[
                    PlanBullet(text="Wrote a pastebin with FastAPI and PostgreSQL", source_ids=["proj_1.b1"])
                ],
            ),
            PlanEntry(id="proj_9", bullets=[]),  # not in the profile
        ],
    )


class StubLLM:
    """Stands in for LLMService: returns a plan and judges claims with `judge`."""

    def __init__(self, plan: Any, judge: Any = None) -> None:
        self.plan = plan
        self.judge = judge or (
            lambda claims: [Verdict(claim_id=c["claim_id"], supported=True, reason="") for c in claims]
        )
        self.requests: list[LLMRequest[Any]] = []

    async def structured(
        self, req: LLMRequest[Any], *, user_id: Any, application_id: Any = None
    ) -> LLMResult[Any]:
        self.requests.append(req)
        if req.purpose == "tailor":
            if isinstance(self.plan, Exception):
                raise self.plan
            return LLMResult(data=self.plan, model="claude-test")
        if isinstance(self.judge, Exception):
            raise self.judge
        claims = json.loads(req.content[0].text.removeprefix("<claims>\n").removesuffix("\n</claims>"))  # type: ignore[union-attr]
        return LLMResult(
            data=req.schema.model_validate({"verdicts": self.judge(claims)}), model="claude-test"
        )


def overstated(claims: list[dict[str, Any]]) -> list[Verdict]:
    return [
        Verdict(
            claim_id=c["claim_id"],
            supported=c["claim_id"] != "exp_1#4",
            reason="'owned' overstates 'organised'",
        )
        for c in claims
    ]


# ---------- claims ----------


def test_claim_checker() -> None:
    checker = ClaimChecker(build_vocab(["Python", "FastAPI", "AWS (Lambda, S3)"]))
    src = "Built REST APIs in FastAPI serving 1,200 requests/sec; cut p99 latency by 40% at Acme."
    ok = checker.problems
    assert ok("Built FastAPI REST APIs handling 1200 requests per second; cut p99 latency 40%", src) == []
    assert ok("Built REST APIs at Acme. Reduced p99 latency by 40%", src) == []  # sentence start isn't a name
    assert ok("Led a team of 5 building FastAPI APIs", src) == [
        'The number "5" isn\'t in the bullets it cites'
    ]
    assert ok("Built FastAPI services on Kubernetes", src) == [
        'Mentions "Kubernetes", which the bullets it cites don\'t'
    ]
    assert ok("Designed APIs for Google using FastAPI", src) == [
        'Mentions "Google", which the bullets it cites don\'t'
    ]
    assert ok("Built Python-based FastAPI APIs", src) == [
        'Mentions "Python", which the bullets it cites don\'t'
    ]
    money = ok("Saved $2M by building FastAPI APIs", src)
    assert len(money) == 2 and "USD" in money[1]
    assert ok("Built APIs at Initech", src, extra="Initech Backend Engineer") == []  # the role's own company
    assert ok("Deployed on Google Cloud", "Deployed services on GCP") == []  # aliases count


def test_skill_backed() -> None:
    vocab = build_vocab(["AWS (Lambda, S3)"])
    listed = {"aws", "lambda", "s3"}
    assert skill_backed("Lambda", listed, "", vocab)
    assert skill_backed("Docker", set(), "Containerized apps with docker", vocab)
    assert not skill_backed("Rust", set(), "Wrote Python", vocab)


# ---------- offline ----------


def test_offline_plan_orders_by_relevance() -> None:
    plan = offline_plan(MASTER, JOB, vocab_for(MASTER).vocab)
    exp_1 = [b.source_ids[0] for b in plan.experience[0].bullets]
    assert set(exp_1[:2]) == {"exp_1.b1", "exp_1.b4"} and exp_1[-1] == "exp_1.b3"
    assert [p.id for p in plan.projects] == ["proj_1"]  # the Kotlin app doesn't help
    # The job's skills first; Docker comes from a bullet, spelled the way the user wrote it.
    assert plan.skills == ["Python", "FastAPI", "PostgreSQL", "Docker", "React", "Excel"]
    assert plan.summary == MASTER.summary and "Python" in plan.focus


async def test_tailor_offline_keeps_wording() -> None:
    out = await tailor(MASTER, JOB, llm=None, user_id=uuid.uuid4())
    assert (
        out.status.value == "passed"
        and out.report["method"] == "offline"
        and out.report["judge"] == "not_needed"
    )
    c = out.content
    assert {b.status for e in c.experience for b in e.bullets} == {"original"}
    assert [(e.company, e.title, e.start) for e in c.experience] == [
        ("Initech", "Backend Engineer", "2022-01"),
        ("Globex", "Frontend Developer", "2020-06"),
    ]
    assert c.contact.email == "jane@example.com" and c.education == MASTER.education
    assert verify(c, MASTER, vocab_for(MASTER)) == []


# ---------- AI path ----------


async def test_tailor_ai_reverts_what_it_cannot_back() -> None:
    llm = StubLLM(ai_plan(), judge=overstated)
    out = await tailor(MASTER, JOB, llm=llm, user_id=uuid.uuid4())  # type: ignore[arg-type]
    assert out.status.value == "fixed" and out.report["method"] == "ai" and out.report["judge"] == "ran"

    exp_1 = out.content.experience[0]
    assert [(b.status, b.text) for b in exp_1.bullets] == [
        ("rewritten", "Built FastAPI REST APIs handling 1,200 requests per second"),
        ("reverted", "Reduced p99 latency by 40% by adding Redis caching"),
        ("original", "Containerised services with Docker"),
        ("reverted", "Organised the team's weekly demo sessions"),
    ]
    # The left-out role keeps its own bullet; the plan can't change company, title or dates.
    exp_2 = out.content.experience[1]
    assert (exp_2.company, exp_2.end, [b.status for b in exp_2.bullets]) == (
        "Globex",
        "2021-12",
        ["original"],
    )
    assert [p.bullets[0].status for p in out.content.projects] == ["rewritten"]
    assert out.content.summary == "Backend engineer who builds Python and FastAPI services."
    assert out.content.skills == [
        TSkill(name="FastAPI", category="Frameworks"),
        TSkill(name="Python", category="Languages"),
        TSkill(name="Docker"),
    ]

    r = out.report
    assert r["counts"] == {
        "bullets": 6,
        "rewritten": 2,
        "original": 2,
        "reverted": 2,
        "dropped": 1,
        "skills_removed": 1,
    }
    actions = {(i["item_id"], i["action"]) for i in r["issues"]}
    assert actions == {("exp_1", "reverted"), ("exp_1", "dropped"), ("skills", "removed")}
    by_text = {i["proposed"]: i for i in r["issues"]}
    assert by_text["Cut p99 latency by 60% with Redis caching"]["problems"] == [
        'The number "60" isn\'t in the bullets it cites'
    ]
    assert "Borrows a bullet (exp_2.b1)" in by_text["Built React dashboards"]["problems"][0]
    assert "overstates" in by_text["Owned the team's demo programme"]["problems"][0]
    assert any("left out Frontend Developer at Globex" in n for n in r["notes"])
    assert any("aren't in your profile" in n for n in r["notes"])
    assert r["final_check"] == []

    tailor_req, judge_req = llm.requests
    assert (
        tailor_req.context
        and "exp_1.b1" in tailor_req.context
        and "jane@example.com" not in tailor_req.context
    )
    judged = json.loads(judge_req.content[0].text.removeprefix("<claims>\n").removesuffix("\n</claims>"))  # type: ignore[union-attr]
    # Only rewordings that passed the rules are judged.
    assert sorted(c["claim_id"] for c in judged) == ["exp_1#0", "exp_1#4", "proj_1#0", "summary"]
    assert out.plan["method"] == "ai" and out.plan["model"] == "claude-test"


async def test_unchecked_rewordings_are_never_used() -> None:
    out = await tailor(MASTER, JOB, llm=StubLLM(ai_plan(), judge=RuntimeError("boom")), user_id=uuid.uuid4())  # type: ignore[arg-type]
    assert out.report["judge"] == "unavailable" and out.status.value == "fixed"
    assert not [b for e in out.content.experience for b in e.bullets if b.status == "rewritten"]
    assert out.content.summary == MASTER.summary and out.content.summary_status == "reverted"


async def test_budget_and_failures_fall_back_offline() -> None:
    out = await tailor(MASTER, JOB, llm=StubLLM(BudgetExceeded("spent")), user_id=uuid.uuid4())  # type: ignore[arg-type]
    assert out.report["method"] == "offline" and "budget" in out.report["notes"][0]
    with pytest.raises(RuntimeError):  # the task retries
        await tailor(
            MASTER, JOB, llm=StubLLM(RuntimeError("down")), user_id=uuid.uuid4(), final_attempt=False
        )  # type: ignore[arg-type]
    out = await tailor(
        MASTER, JOB, llm=StubLLM(RuntimeError("down")), user_id=uuid.uuid4(), final_attempt=True
    )  # type: ignore[arg-type]
    assert out.report["method"] == "offline" and out.status.value == "passed"


async def test_verify_catches_tampering() -> None:
    out = await tailor(MASTER, JOB, llm=None, user_id=uuid.uuid4())
    checker = vocab_for(MASTER)
    c = out.content.model_copy(deep=True)
    c.experience[0].bullets[0].text = "Built APIs serving 9,000 requests per second"
    c.experience[1].title = "Engineering Manager"
    c.skills.append(TSkill(name="Kubernetes"))
    problems = verify(c, MASTER, checker)
    assert len(problems) == 3
    assert any("doesn't match your wording" in p for p in problems)
    assert any("Engineering Manager" in p for p in problems)
    assert 'Skill "Kubernetes" isn\'t in your profile' in problems


# ---------- diff ----------


def test_word_ops_rebuild_both_sides() -> None:
    old, new = "Reduced p99 latency by 40% by adding Redis", "Cut p99 latency 40% with Redis caching"
    ops = word_ops(old, new)
    assert "".join(t for op, t in ops if op != "delete") == new
    assert ops[:2] == [["delete", "Reduced "], ["insert", "Cut "]]
    assert "".join(t for op, t in ops if op == "delete").split() == ["Reduced", "by", "by", "adding"]


async def test_build_diff() -> None:
    out = await tailor(MASTER, JOB, llm=StubLLM(ai_plan(), judge=overstated), user_id=uuid.uuid4())  # type: ignore[arg-type]
    d = build_diff(MASTER, out.content)
    items = {i["id"]: i for i in d["items"]}
    assert items["exp_1"]["change"] == "kept" and items["exp_1"]["reordered"] is True
    assert items["exp_1"]["bullets_left_out"] == []
    assert items["proj_2"]["change"] == "left_out"
    assert d["skills"]["left_out"] == ["PostgreSQL", "React", "Excel"]
    assert d["skills"]["added_from_bullets"] == ["Docker"]
    first = d["bullets"][0]
    assert first["status"] == "rewritten" and first["sources"] == [MASTER.experience[0].bullets[0].text]
    assert {op for op, _ in first["ops"]} == {"equal", "delete", "insert"}
    assert d["summary"]["status"] == "rewritten"
    assert d["sections"]["tailored"] == ["summary", "skills", "experience", "projects", "education"]


# ---------- rendering ----------


async def test_render_html_and_docx() -> None:
    out = await tailor(MASTER, JOB, llm=None, user_id=uuid.uuid4())
    html = render_html(out.content)
    assert "Jane &lt;Doe&gt;" in html and "<h2>Experience</h2>" in html
    assert "Jan 2022 – Present" in html and "Initech" in html
    assert html.index("<h2>Summary</h2>") < html.index("<h2>Skills</h2>") < html.index("<h2>Experience</h2>")

    import docx

    doc = docx.Document(io.BytesIO(render_docx(out.content)))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Jane <Doe>" in text and "EXPERIENCE" in text
    assert "Built REST APIs in FastAPI serving 1,200 requests per second" in text

    assert file_name(out.content, "Acme / Co", "pdf") == "Jane Doe - Acme  Co.pdf"
    assert (
        dates("2020-06", "2021-12", False) == "Jun 2020 – Dec 2021" and dates(None, "2020", False) == "2020"
    )


async def test_real_pdf() -> None:
    out = await tailor(MASTER, JOB, llm=None, user_id=uuid.uuid4())
    try:
        pdf = await html_to_pdf(render_html(out.content))
    except RenderError as e:
        pytest.skip(str(e))
    from pypdf import PdfReader

    text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert pdf.startswith(b"%PDF-") and "Jane <Doe>" in text and "Initech" in text
