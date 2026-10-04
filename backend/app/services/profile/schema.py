"""Master profile data model.

`ParsedResume` is what the LLM returns (no IDs - the model must never invent identifiers).
`MasterProfileData` is what we store: every item carries a stable ID (exp_1, exp_1.b2, proj_1,
edu_1, cert_1, skill:python) so tailored resumes can cite their sources and be validated against
the master profile (Phase 3).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# ---------- LLM output (no IDs) ----------


class PLink(BaseModel):
    label: str = Field(description="e.g. GitHub, LinkedIn, Portfolio")
    url: str


class PContact(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[PLink] = Field(default_factory=list)


class PExperience(BaseModel):
    company: str
    title: str
    location: str | None = None
    start: str | None = Field(None, description="YYYY-MM or YYYY, exactly as evidenced in the resume")
    end: str | None = Field(None, description="YYYY-MM, YYYY, or null if current")
    current: bool = False
    bullets: list[str] = Field(default_factory=list, description="Verbatim bullet points / achievements")
    skills: list[str] = Field(default_factory=list, description="Technologies explicitly mentioned for this role")


class PProject(BaseModel):
    name: str
    url: str | None = None
    bullets: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class PEducation(BaseModel):
    institution: str
    degree: str | None = None
    field: str | None = None
    start: str | None = None
    end: str | None = None
    grade: str | None = None


class PCertification(BaseModel):
    name: str
    issuer: str | None = None
    date: str | None = None


class PSkill(BaseModel):
    name: str
    category: str | None = Field(None, description="e.g. Languages, Frameworks, Cloud, Tools")


class ParsedResume(BaseModel):
    contact: PContact = Field(default_factory=PContact)
    summary: str | None = None
    skills: list[PSkill] = Field(default_factory=list)
    experience: list[PExperience] = Field(default_factory=list)
    projects: list[PProject] = Field(default_factory=list)
    education: list[PEducation] = Field(default_factory=list)
    certifications: list[PCertification] = Field(default_factory=list)
    total_years_experience: float | None = Field(
        None, description="Only if computable from the dates in the resume"
    )


# ---------- Stored profile (with stable IDs) ----------


class Bullet(BaseModel):
    id: str | None = None
    text: str


class Link(PLink):
    pass


class Contact(PContact):
    links: list[Link] = Field(default_factory=list)  # type: ignore[assignment]


class Experience(BaseModel):
    id: str | None = None
    company: str
    title: str
    location: str | None = None
    start: str | None = None
    end: str | None = None
    current: bool = False
    bullets: list[Bullet] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class Project(BaseModel):
    id: str | None = None
    name: str
    url: str | None = None
    bullets: list[Bullet] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class Education(PEducation):
    id: str | None = None


class Certification(PCertification):
    id: str | None = None


class Skill(PSkill):
    id: str | None = None


class MasterProfileData(BaseModel):
    contact: Contact = Field(default_factory=Contact)
    summary: str | None = None
    skills: list[Skill] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    total_years_experience: float | None = None
