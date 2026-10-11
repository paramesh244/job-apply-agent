"""Tailored resume data.

`TailorPlan` is what the model returns. It holds only what may change between versions: order,
selection and wording, with every reworded bullet citing the master bullets it restates. Employer
names, titles, dates, degrees and institutions aren't in it: code copies those from the master
profile, so they can't be invented.

`TailoredResume` is the assembled, validated result stored in `resume_versions.content` and
rendered to HTML, PDF and DOCX.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.services.profile.schema import Certification, Contact, Education

Section = Literal["summary", "skills", "experience", "projects", "education", "certifications"]
SECTIONS: list[Section] = ["summary", "skills", "experience", "projects", "education", "certifications"]

# ---------- model output ----------


class PlanBullet(BaseModel):
    text: str = Field(description="The bullet as it should appear on this resume")
    source_ids: list[str] = Field(
        description="IDs of the master bullets this bullet restates, all from the same role or project"
    )


class PlanEntry(BaseModel):
    id: str = Field(description="A role (exp_N) or project (proj_N) ID from the master profile")
    bullets: list[PlanBullet]


class TailorPlan(BaseModel):
    focus: str = Field(description="One sentence for the candidate: what this version emphasises and why")
    section_order: list[Section]
    summary: str | None = Field(description="Reworded summary, or null to leave the summary out")
    summary_source_ids: list[str] = Field(
        description='What the summary restates: "summary" for the master summary, and/or bullet IDs'
    )
    skills: list[str] = Field(description="Skill names to list, most relevant to this job first")
    experience: list[PlanEntry] = Field(description="Every role, with its bullets in the order to show")
    projects: list[PlanEntry] = Field(description="Projects to include, most relevant first")


class Verdict(BaseModel):
    claim_id: str
    supported: bool
    reason: str = Field(description="Short; for unsupported claims, what the sources don't say")


class JudgeResult(BaseModel):
    verdicts: list[Verdict]


# ---------- stored result ----------

# original: master text unchanged. rewritten: reworded and verified. reverted: a rewording failed a
# check, so the master text is shown instead.
BulletStatus = Literal["original", "rewritten", "reverted"]


class TBullet(BaseModel):
    text: str
    source_ids: list[str]
    status: BulletStatus = "original"


class TExperience(BaseModel):
    id: str
    company: str
    title: str
    location: str | None = None
    start: str | None = None
    end: str | None = None
    current: bool = False
    bullets: list[TBullet] = Field(default_factory=list)


class TProject(BaseModel):
    id: str
    name: str
    url: str | None = None
    bullets: list[TBullet] = Field(default_factory=list)


class TSkill(BaseModel):
    name: str
    category: str | None = None


class TailoredResume(BaseModel):
    contact: Contact = Field(default_factory=Contact)
    summary: str | None = None
    summary_status: BulletStatus | None = None
    section_order: list[Section] = Field(default_factory=lambda: list(SECTIONS))
    skills: list[TSkill] = Field(default_factory=list)
    experience: list[TExperience] = Field(default_factory=list)
    projects: list[TProject] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
