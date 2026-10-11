from datetime import UTC, date, datetime

import pytest

from app.models import EngineSettings
from app.models.enums import UnknownApplicantsPolicy, WorkMode
from app.services.discovery.jd import JDAnalysis
from app.services.discovery.matching import (
    ProfileRules,
    ScoreInput,
    applicants_filter,
    cheap_filter,
    must_haves_mentioned,
    score,
    title_similarity,
)
from app.services.discovery.parse import (
    age_from_date,
    age_from_text,
    applicants_from_text,
    dedupe_key,
    experience_from_text,
    location_matches,
)
from app.services.discovery.sources.linkedin import parse_detail, parse_search
from app.services.engine import in_run_window


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5 hours ago", (5, 6)),
        ("1 day ago", (24, 48)),
        ("Just now", (0, 1)),
        ("an hour ago", (1, 2)),
        ("30+ days ago", (720, 744)),
        ("Few Hours Ago", None),
        ("Today", (0, 24)),
        ("", None),
    ],
)
def test_age_from_text(text: str, expected: tuple[float, float] | None) -> None:
    assert age_from_text(text) == expected


def test_age_from_date_covers_the_whole_day() -> None:
    now = datetime(2026, 10, 5, 4, 30, tzinfo=UTC)  # 10:00 in Kolkata
    assert age_from_date(date(2026, 10, 5), now=now) == (0.0, 10.0)
    assert age_from_date(date(2026, 10, 4), now=now) == (10.0, 34.0)


@pytest.mark.parametrize(
    ("text", "lower", "upper"),
    [
        ("30 applicants", 30, 30),
        ("Over 200 applicants", 201, None),
        ("Be among the first 25 applicants", 0, 24),
        ("Under 10 applicants", 0, 9),
        ("1,204 applicants", 1204, 1204),
        ("100+ applicants", 100, None),
    ],
)
def test_applicants_from_text(text: str, lower: int, upper: int | None) -> None:
    a = applicants_from_text(text)
    assert a is not None and (a.lower, a.upper) == (lower, upper)


def test_experience_and_dedupe_and_cities() -> None:
    assert experience_from_text("6-11 Yrs") == (6, 11)
    assert experience_from_text("5+ years") == (5, None)
    assert experience_from_text("Fresher") == (0, 1)
    # The same job across platforms: company suffixes, title noise and city spellings don't matter.
    assert dedupe_key(
        "Acme Technologies Pvt Ltd", "Backend Engineer (Remote)", "Bangalore, Karnataka"
    ) == dedupe_key("ACME", "Backend Engineer", "Bengaluru")
    assert location_matches("Bengaluru, Hyderabad, Pune", ["Pune"])
    assert location_matches("Gurgaon, Haryana", ["Gurugram"])
    assert location_matches("Bengaluru East, Karnataka, India", ["Bengaluru"])
    assert location_matches("Greater Bengaluru Area", ["Bangalore"])
    assert location_matches("Bangalore Urban, Karnataka", ["Bengaluru"])
    assert not location_matches("Mumbai", ["Pune"])
    assert not location_matches("Pune", ["Pun"])  # whole words only


def rules(**kw: object) -> ProfileRules:
    base: dict = dict(
        titles=["Backend Engineer"],
        locations=["Bengaluru"],
        work_modes=[],
        company_blacklist=["Evil Corp"],
        company_whitelist=[],
        must_have_skills=[],
        nice_skills=[],
        exp_min=None,
        exp_max=None,
        salary_min=None,
        max_post_age_hours=24,
        max_applicants=10,
        unknown_applicants_policy=UnknownApplicantsPolicy.allow,
        scoring_weights={"skills": 40, "title": 20, "experience": 15, "location": 15, "salary": 10},
    )
    return ProfileRules(**(base | kw))


def test_cheap_filters() -> None:
    r = rules(work_modes=["remote", "hybrid"], exp_max=5)
    ok = dict(company="Acme", location="Bengaluru", work_mode=None, exp_min=None, exp_max=None, age_min_h=2)
    assert cheap_filter(r, **ok) is None
    assert cheap_filter(r, **ok | {"age_min_h": 25}) == "Posted 25 h ago; your limit is 24 h"
    assert (
        cheap_filter(r, **ok | {"company": "Evil Corp India"})
        == "Evil Corp India is on your never-apply list"
    )
    assert cheap_filter(r, **ok | {"location": "Chennai"}).startswith("Located in Chennai")
    assert (
        cheap_filter(r, **ok | {"location": "Chennai", "work_mode": WorkMode.remote}) is None
    )  # remote is fine
    assert cheap_filter(r, **ok | {"location": "KA"}) is None  # too vague to judge
    assert cheap_filter(r, **ok | {"work_mode": WorkMode.onsite}) == "Onsite job; you want remote, hybrid"
    assert cheap_filter(r, **ok | {"exp_min": 8}) == "Asks for 8+ years; your range ends at 5"


def test_applicant_and_must_have_filters() -> None:
    allow, deny = rules(), rules(unknown_applicants_policy=UnknownApplicantsPolicy.deny)
    assert applicants_filter(allow, 4, 4, "4 applicants") is None
    assert applicants_filter(allow, 30, 30, "30 applicants") == "30 applicants; your limit is 10"
    assert applicants_filter(allow, None, None, None) is None
    assert applicants_filter(deny, None, None, None).startswith("Applicant count not shown")
    assert applicants_filter(deny, 0, 24, "Be among the first 25 applicants").startswith('Only "Be among')

    r = rules(
        must_have_skills=["Python", "Kafka", "postgres", "RESTfull", "backend development", "AI agents"]
    )
    jd = JDAnalysis(required=["python", "postgresql", "rest"])
    text = "We use Python and PostgreSQL to build REST APIs. Strong backend development skills."
    assert must_haves_mentioned(r, jd, text) == ["Python", "postgres", "RESTfull", "backend development"]
    assert must_haves_mentioned(r, jd, None) == []  # no description: can't judge


def test_must_haves_lower_the_score_instead_of_filtering() -> None:
    base = dict(
        title="Backend Engineer",
        location="Bengaluru",
        work_mode=None,
        exp_min=None,
        exp_max=None,
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        user_skills={"python"},
        user_years=3,
    )
    jd = JDAnalysis(required=["python"])
    r = rules(must_have_skills=["Kafka", "Go"])
    _, none_hit, _ = score(r, ScoreInput(**base, jd=jd, description="Python only."))
    assert none_hit["skills"]["points"] == 10.0  # 40 * 0.25
    assert none_hit["skills"]["note"].endswith("mentions none of your must-have skills")
    _, some_hit, _ = score(r, ScoreInput(**base, jd=jd, description="Python and Kafka."))
    assert (
        some_hit["skills"]["points"] == 40.0
        and "mentions your must-haves Kafka" in some_hit["skills"]["note"]
    )


def test_title_similarity() -> None:
    assert title_similarity("Senior Backend Developer", ["Backend Engineer"])[0] == pytest.approx(0.75 + 0.25)
    assert title_similarity("Marketing Manager", ["Backend Engineer"])[0] == 0
    assert title_similarity("Full-Stack Engineer", ["Fullstack Developer"])[0] == 1.0


def test_score_explains_itself() -> None:
    jd = JDAnalysis(required=["python", "kafka"], nice=["docker"], min_years=2, max_years=5)
    total, breakdown, explanation = score(
        rules(salary_min=1_500_000),
        ScoreInput(
            title="Backend Engineer",
            location="Bengaluru",
            work_mode=None,
            exp_min=None,
            exp_max=None,
            salary_min=None,
            salary_max=None,
            salary_currency=None,
            jd=jd,
            user_skills={"python", "docker"},
            user_years=3,
        ),
    )
    assert breakdown["skills"]["note"] == "You have 1 of 2 required, 1 of 1 nice-to-have; missing kafka"
    assert breakdown["skills"]["points"] == pytest.approx(40 * 3 / 5)
    assert breakdown["experience"]["note"] == "Needs 2-5 years; you have 3"
    assert breakdown["salary"] == {"points": 5.0, "max": 10.0, "note": "Salary not listed"}
    assert total == round(24 + 20 + 15 + 15 + 5)
    assert explanation.startswith("Skills 24/40: You have 1 of 2 required")


LINKEDIN_SEARCH = """
<li><div class="base-search-card" data-entity-urn="urn:li:jobPosting:4474209723">
  <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/backend-at-acme-4474209723?trk=x"></a>
  <h3 class="base-search-card__title"> Senior Python Backend Developer </h3>
  <h4 class="base-search-card__subtitle"><a>Wissen Technology</a></h4>
  <div class="base-search-card__metadata">
    <span class="job-search-card__location">Bengaluru, Karnataka, India</span>
    <time class="job-search-card__listdate--new" datetime="2026-10-04">5 hours ago</time>
  </div></div></li>
<li><div class="base-search-card"><h3 class="base-search-card__title">No id</h3></div></li>
"""

LINKEDIN_DETAIL = """
<div class="show-more-less-html__markup"><p>We need <b>Python</b>.</p><ul><li>FastAPI</li></ul></div>
<figcaption class="num-applicants__caption">Over 200 applicants</figcaption>
<ul><li class="description__job-criteria-item">
<h3 class="description__job-criteria-subheader">Employment type</h3>
<span class="description__job-criteria-text">Full-time</span></li></ul>
"""


def test_linkedin_parsers() -> None:
    (f,) = parse_search(LINKEDIN_SEARCH)
    assert (f.external_id, f.title, f.company) == (
        "4474209723",
        "Senior Python Backend Developer",
        "Wissen Technology",
    )
    assert (f.location, f.posted_text, f.age_min_h) == ("Bengaluru, Karnataka, India", "5 hours ago", 5)
    assert f.url == "https://www.linkedin.com/jobs/view/4474209723"
    d = parse_detail(LINKEDIN_DETAIL)
    assert d.description == "We need Python.\n• FastAPI"
    assert (d.applicants.lower, d.applicants.upper) == (201, None)  # type: ignore[union-attr]
    assert d.employment_type == "Full-time" and d.still_open
    assert not parse_detail("<p>No longer accepting applications</p>").still_open


def test_run_windows() -> None:
    es = EngineSettings(
        timezone="Asia/Kolkata", run_windows=[{"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "21:00"}]
    )
    monday_10am = datetime(2026, 10, 5, 4, 30, tzinfo=UTC)  # 10:00 IST, a Monday
    assert in_run_window(es, monday_10am)
    assert not in_run_window(es, datetime(2026, 10, 5, 16, 0, tzinfo=UTC))  # 21:30 IST
    assert not in_run_window(es, datetime(2026, 10, 4, 4, 30, tzinfo=UTC))  # Sunday
    overnight = EngineSettings(
        timezone="Asia/Kolkata", run_windows=[{"days": list(range(7)), "start": "22:00", "end": "06:00"}]
    )
    assert in_run_window(overnight, datetime(2026, 10, 4, 20, 0, tzinfo=UTC))  # 01:30 IST
