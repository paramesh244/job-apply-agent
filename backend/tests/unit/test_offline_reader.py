from datetime import date

import pytest

from app.services.profile.offline_reader import _norm_date, read_resume

TODAY = date(2026, 10, 4)

# Single-line role headers with dates on the right, categorised skills, wrapped bullets.
DATES_RIGHT = """\
Asha Rao
Pune | +91 98765 43210 | asha.rao@example.com | LinkedIn | GitHub

PROFESSIONAL SUMMARY
Backend engineer with 4 years of experience building payment systems and AI-
powered services.

EXPERIENCE
Senior Software Engineer - Finly Technologies Pvt Ltd, Pune          Mar 2023 - Present
• Built a Kafka-based ledger in Go handling 3M transactions a day across
multiple regions.
• Cut p95 API latency by 40% with Redis caching
Software Engineer - Acme Corp, Bengaluru                            Jul 2021 - Feb 2023
• Shipped React dashboards for operations teams.

TECHNICAL SKILLS
Languages: Go, Python, TypeScript
Cloud : AWS (Lambda, S3), Docker, Kubernetes
Data: PostgreSQL, Redis, Kafka

PROJECTS
•
Invoice Parser
• Extracts line items from scanned invoices using OCR and
Python.
Ledger Viz | React, D3.js
• Interactive graph of account flows.

EDUCATION
B.Tech in Computer Science          2017 - 2021
IIT Bombay
CGPA: 8.7/10

CERTIFICATIONS
AWS Certified Solutions Architect - Amazon Web Services (2024)
"""

# Company and dates on one line, title on the next; "Title at Company"; inline "Skills:" line.
COMPANY_FIRST = """\
RAHUL MEHTA
rahul@example.com
+1 (415) 555-0134
https://rahul.dev

Work Experience
Globex Inc | 01/2020 - 12/2022
Data Analyst
- Built churn models in Python and SQL.
Product Analyst at Initech
2023 – Present
- Owns the pricing experiment pipeline.

Skills: Python, SQL, Tableau, Excel

Education
Master of Science in Statistics, Stanford University, 2018 - 2020
"""


def test_reads_dates_on_the_right_layout() -> None:
    r = read_resume(
        DATES_RIGHT,
        ["https://www.linkedin.com/in/asha", "https://github.com/asha", "mailto:x@y.z"],
        today=TODAY,
    )
    c = r.contact
    assert (c.name, c.email, c.phone, c.location) == (
        "Asha Rao",
        "asha.rao@example.com",
        "+91 98765 43210",
        "Pune",
    )
    assert [(link.label, link.url) for link in c.links] == [
        ("LinkedIn", "https://www.linkedin.com/in/asha"),
        ("GitHub", "https://github.com/asha"),
    ]
    assert r.summary and "AI-powered services" in r.summary
    assert r.total_years_experience == 4.0  # the resume's own claim wins over date arithmetic

    first, second = r.experience
    assert (first.title, first.company, first.location) == (
        "Senior Software Engineer",
        "Finly Technologies Pvt Ltd",
        "Pune",
    )
    assert (first.start, first.end, first.current) == ("2023-03", None, True)
    assert first.bullets == [
        "Built a Kafka-based ledger in Go handling 3M transactions a day across multiple regions.",
        "Cut p95 API latency by 40% with Redis caching",
    ]
    assert set(first.skills) == {"Go", "Redis", "Kafka"}
    assert (second.title, second.company, second.location) == ("Software Engineer", "Acme Corp", "Bengaluru")
    assert (second.start, second.end, second.current) == ("2021-07", "2023-02", False)

    assert [(s.name, s.category) for s in r.skills][:4] == [
        ("Go", "Languages"),
        ("Python", "Languages"),
        ("TypeScript", "Languages"),
        ("AWS (Lambda, S3)", "Cloud"),
    ]

    invoice, viz = r.projects
    assert invoice.name == "Invoice Parser"
    assert invoice.bullets == ["Extracts line items from scanned invoices using OCR and Python."]
    assert (viz.name, viz.skills[:2]) == ("Ledger Viz", ["React", "D3.js"])

    (edu,) = r.education
    assert (edu.degree, edu.field, edu.institution) == ("B.Tech", "Computer Science", "IIT Bombay")
    assert (edu.start, edu.end, edu.grade) == ("2017", "2021", "CGPA: 8.7/10")

    (cert,) = r.certifications
    assert (cert.name, cert.issuer, cert.date) == (
        "AWS Certified Solutions Architect",
        "Amazon Web Services",
        "2024",
    )


def test_reads_company_first_layout() -> None:
    r = read_resume(COMPANY_FIRST, today=TODAY)
    assert r.contact.name == "Rahul Mehta"
    assert r.contact.phone == "+1 (415) 555-0134"
    assert [link.url for link in r.contact.links] == ["https://rahul.dev"]

    globex, initech = r.experience
    assert (globex.title, globex.company, globex.start, globex.end) == (
        "Data Analyst",
        "Globex Inc",
        "2020-01",
        "2022-12",
    )
    assert globex.bullets == ["Built churn models in Python and SQL."]
    assert set(globex.skills) == {"Python", "SQL"}
    assert (initech.title, initech.company, initech.start, initech.current) == (
        "Product Analyst",
        "Initech",
        "2023",
        True,
    )

    assert [s.name for s in r.skills] == ["Python", "SQL", "Tableau", "Excel"]
    (edu,) = r.education
    assert (edu.degree, edu.field, edu.institution) == (
        "Master of Science",
        "Statistics",
        "Stanford University",
    )
    assert (edu.start, edu.end) == ("2018", "2020")
    # No claim in a summary, so years come from the dates: 2020-01..2022-12 plus 2023-01..now.
    assert r.total_years_experience == pytest.approx(6.8, abs=0.1)


def test_unrecognised_text_gives_an_empty_but_valid_profile() -> None:
    r = read_resume(
        "Some notes that are not a resume at all, just a long sentence about nothing.", today=TODAY
    )
    assert r.experience == [] and r.skills == [] and r.education == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Feb 2026", "2026-02"),
        ("Sept. 2019", "2019-09"),
        ("03/2019", "2019-03"),
        ("2019-3", "2019-03"),
        ("2020", "2020"),
        ("Jan '21", "2021-01"),
        ("13/2020", None),
        ("91-9008", None),
        ("1890", None),
    ],
)
def test_normalises_dates(raw: str, expected: str | None) -> None:
    assert _norm_date(raw) == expected
