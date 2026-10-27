"""Picking a role resume for a job when tailoring is off."""

import uuid

import pytest

from app.models import RoleResume, SearchProfile
from app.services.discovery.jd import analyse
from app.services.resume.roles import Candidate, pick, read_skills


def candidate(name: str, titles: list[str], must: list[str], skills: list[str]) -> Candidate:
    sp = SearchProfile(id=uuid.uuid4(), name=name, titles=titles, must_have_skills=must, nice_skills=[])
    rr = RoleResume(id=uuid.uuid4(), search_profile_id=sp.id, filename=f"{name}.pdf", skills=skills)
    return Candidate(rr, sp)


NODE = candidate(
    "Node.js backend",
    ["Node.js Developer", "Backend Engineer"],
    ["Node.js"],
    ["node.js", "express", "mongodb", "postgresql", "docker", "rest"],
)
NODE_AI = candidate(
    "Node.js + AI",
    ["AI Engineer", "Node.js Developer"],
    ["Node.js", "LLM"],
    ["node.js", "express", "large language models", "langchain", "openai", "rest"],
)
PY_AI = candidate(
    "Python + AI",
    ["AI Engineer", "ML Engineer"],
    ["Python", "LLM"],
    ["python", "fastapi", "large language models", "langchain", "pytorch", "retrieval-augmented generation"],
)
PY = candidate(
    "Python backend",
    ["Python Developer", "Backend Engineer"],
    ["Python"],
    ["python", "django", "fastapi", "postgresql", "docker", "rest"],
)
ALL = [NODE, NODE_AI, PY_AI, PY]


def choose(title: str, description: str, found_by: Candidate | None = None) -> str:
    jd = analyse(description, title=title)
    chosen = pick(
        ALL, title=title, jd=jd, description=description, found_by=found_by.profile.id if found_by else None
    )
    assert chosen is not None
    return chosen.candidate.profile.name


@pytest.mark.parametrize(
    ("title", "description", "expected"),
    [
        (
            "Backend Developer",
            "Requirements:\n- 3+ years building REST APIs with Node.js and Express\n- MongoDB, Docker",
            "Node.js backend",
        ),
        (
            "Software Engineer - GenAI",
            "Requirements:\n- Node.js and Express\n- Experience building LLM apps with LangChain and OpenAI",
            "Node.js + AI",
        ),
        (
            "Python Developer",
            "Requirements:\n- Python, Django or FastAPI\n- PostgreSQL, Docker, REST APIs",
            "Python backend",
        ),
        (
            "AI Engineer",
            "Requirements:\n- Python, FastAPI\n- LLMs, RAG pipelines, LangChain\nGood to have:\n- PyTorch",
            "Python + AI",
        ),
    ],
)
def test_picks_the_resume_for_the_kind_of_role(title: str, description: str, expected: str) -> None:
    # Found by a different profile than the right one, so the tie-break isn't what decides.
    assert choose(title, description, found_by=PY if expected != "Python backend" else NODE) == expected


def test_profile_that_found_the_job_wins_a_tie() -> None:
    a = candidate("A", [], [], ["go"])
    b = candidate("B", [], [], ["go"])
    jd = analyse("Requirements:\n- Go", title="Go Developer")
    assert pick([a, b], title="Go Developer", jd=jd, description="Go", found_by=b.profile.id).candidate is b
    assert pick([a, b], title="Go Developer", jd=jd, description="Go", found_by=a.profile.id).candidate is a


def test_no_resumes_no_pick() -> None:
    assert pick([], title="x", jd=analyse("Python"), description="Python") is None


def test_reason_names_coverage_and_must_haves() -> None:
    desc = "Requirements:\n- Node.js, Express, MongoDB"
    chosen = pick([NODE], title="Backend Developer", jd=analyse(desc), description=desc)
    assert chosen is not None
    assert chosen.reason == "has 3 of the 3 required skills; the job mentions 1 of its 1 must-haves (Node.js)"


def test_read_skills_from_a_text_resume() -> None:
    text = b"Jane Doe\nBackend engineer. Built REST APIs with Node.js, Express and MongoDB on AWS.\n"
    assert read_skills("text/plain", text, known=["Fastify"]) == [
        "aws",
        "express",
        "mongodb",
        "node.js",
        "rest",
    ]
