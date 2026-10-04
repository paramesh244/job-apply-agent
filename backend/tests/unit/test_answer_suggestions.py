from app.services.profile.answers import suggest_answers
from app.services.profile.schema import Contact, Education, Experience, Link, MasterProfileData


def by_key(p: MasterProfileData) -> dict[str, str]:
    return {s.key: s.answer for s in suggest_answers(p)}


def test_suggests_what_the_resume_answers() -> None:
    p = MasterProfileData(
        contact=Contact(location="Bengaluru", links=[
            Link(label="LinkedIn", url="https://www.linkedin.com/in/asha/"),
            Link(label="GitHub", url="https://github.com/asha"),
            Link(label="Blog", url="https://asha.dev"),
        ]),
        total_years_experience=2.5,
        experience=[
            Experience(title="Backend Developer", company="Old Co", start="2022-01", end="2024-01"),
            Experience(title="AI Backend Developer", company="Lenditt", start="2024-02", current=True),
        ],
        education=[
            Education(institution="JSS College", degree="Bachelor of Computer Application (BCA)"),
            Education(institution="PES University", degree="Master of Computer Application (MCA)"),
        ],
    )
    assert by_key(p) == {
        "total_experience_years": "2.5",
        "current_location": "Bengaluru",
        "current_company": "Lenditt",
        "current_job_title": "AI Backend Developer",
        "highest_qualification": "Master of Computer Application (MCA)",
        "linkedin_url": "https://www.linkedin.com/in/asha/",
        "github_url": "https://github.com/asha",
        "portfolio_url": "https://asha.dev",
    }


def test_skips_what_the_resume_does_not_say() -> None:
    p = MasterProfileData(
        total_years_experience=4.0,
        experience=[Experience(title="Engineer", company="Done Co", start="2019", end="2023")],  # not current
        education=[Education(institution="IIT Bombay", degree="B.Tech", field="Computer Science")],
        contact=Contact(links=[Link(label="LinkedIn", url="linkedin.com/in/no-scheme")]),  # not a usable URL
    )
    assert by_key(p) == {"total_experience_years": "4", "highest_qualification": "B.Tech in Computer Science"}
