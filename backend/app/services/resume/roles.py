"""Role resumes: resumes the user wrote for each kind of role, one per search profile. With
tailoring off, each matched job gets the one that fits it best, sent exactly as uploaded.

Picking needs no AI. Each resume scores on three things:
  coverage: how many of the job's skills the resume (or its search profile) has;
  focus: how many of its search profile's must-have skills the job mentions;
  title: how close the job title is to the profile's titles.
Focus is what separates overlapping resumes: a plain Node.js backend job covers the "Node.js
backend" profile's must-haves but not the AI ones of "Node.js + AI", so it gets the backend resume.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, JDExtraction, Job, RoleResume, SearchProfile
from app.models.enums import Actor
from app.services.discovery.jd import JDAnalysis, analyse
from app.services.discovery.matching import ProfileRules, must_haves_mentioned, title_similarity
from app.services.events import emit_event
from app.services.profile.files import extract_text
from app.services.profile.skills import normalize_skills

WEIGHTS = {"coverage": 0.5, "focus": 0.35, "title": 0.15}


def read_skills(content_type: str, data: bytes, known: list[str]) -> list[str]:
    """Normalized skills named anywhere in the file. Raises UnsupportedFile when it has no text."""
    text, _ = extract_text(content_type, data)
    found = analyse(text, known=known)
    return sorted({*found.required, *found.nice})


@dataclass
class Candidate:
    resume: RoleResume
    profile: SearchProfile

    @property
    def skills(self) -> set[str]:
        listed = normalize_skills([*self.profile.must_have_skills, *self.profile.nice_skills])
        return {*self.resume.skills, *listed}


@dataclass
class Pick:
    candidate: Candidate
    fit: float  # 0..1
    reason: str


def fit(c: Candidate, *, title: str, jd: JDAnalysis, description: str | None) -> tuple[float, str]:
    """(0..1, why) for one resume against one job."""
    have = c.skills
    want = 2 * len(jd.required) + len(jd.nice)
    hit_r = [s for s in jd.required if s in have]
    hit_n = [s for s in jd.nice if s in have]
    coverage = (2 * len(hit_r) + len(hit_n)) / want if want else 0.5
    must = c.profile.must_have_skills
    hits = must_haves_mentioned(ProfileRules.of(c.profile), jd, description) if must else []
    focus = len(hits) / len(must) if must else 0.5
    sim = title_similarity(title, c.profile.titles)[0] if c.profile.titles else 0.5
    total = WEIGHTS["coverage"] * coverage + WEIGHTS["focus"] * focus + WEIGHTS["title"] * sim

    if jd.required:
        why = f"has {len(hit_r)} of the {len(jd.required)} required skills"
    elif jd.nice:
        why = f"has {len(hit_n)} of the {len(jd.nice)} skills the job lists"
    else:
        why = "no skills recognised in the job"
    if must:
        why += f"; the job mentions {len(hits)} of its {len(must)} must-haves"
        if hits:
            why += f" ({', '.join(hits[:4])})"
    return total, why


def pick(
    candidates: list[Candidate],
    *,
    title: str,
    jd: JDAnalysis,
    description: str | None,
    found_by: uuid.UUID | None = None,
) -> Pick | None:
    """The best-fitting resume; on a tie, the one whose search profile found the job."""
    best: tuple[tuple[float, bool], Pick] | None = None
    for c in candidates:
        total, why = fit(c, title=title, jd=jd, description=description)
        key = (round(total, 3), c.profile.id == found_by)
        if best is None or key > best[0]:
            best = (key, Pick(c, total, why))
    return best[1] if best else None


async def candidates(session: AsyncSession, user_id: uuid.UUID) -> list[Candidate]:
    rows = await session.execute(
        select(RoleResume, SearchProfile)
        .join(SearchProfile, SearchProfile.id == RoleResume.search_profile_id)
        .where(RoleResume.user_id == user_id)
        .order_by(SearchProfile.created_at)
    )
    return [Candidate(rr, sp) for rr, sp in rows.tuples()]


async def jd_for(session: AsyncSession, job: Job) -> JDAnalysis:
    """The job's stored skill reading, else a fresh one."""
    jd = await session.get(JDExtraction, job.id)
    if jd is not None:
        return JDAnalysis(list(jd.required_skills), list(jd.nice_skills), jd.min_years)
    return analyse(job.description, title=job.title, tags=job.skills)


async def pick_for_job(
    session: AsyncSession, app: Application, job: Job, jd: JDAnalysis | None = None
) -> Pick | None:
    jd = jd or await jd_for(session, job)
    return pick(
        await candidates(session, app.user_id),
        title=job.title,
        jd=jd,
        description=job.description,
        found_by=app.search_profile_id,
    )


async def use_role_resume(
    session: AsyncSession, app: Application, job: Job, jd: JDAnalysis | None = None
) -> Pick | None:
    """Tailoring is off: point the job at the best-fitting role resume and say which and why."""
    chosen = await pick_for_job(session, app, job, jd)
    app.role_resume_id = chosen.candidate.resume.id if chosen else None
    where = f'"{job.title}" at {job.company}'
    if chosen:
        message = (
            f"Chose your {chosen.candidate.profile.name} resume ({chosen.candidate.resume.filename}) "
            f"for {where}: it {chosen.reason}"
        )
    else:
        message = (
            f"No role resumes uploaded, so {where} will use your master resume as uploaded. "
            "Add one to each search profile in Preferences."
        )
    await emit_event(
        session,
        user_id=app.user_id,
        type="resume.chosen",
        application_id=app.id,
        actor=Actor.agent,
        level="info" if chosen else "warning",
        message=message,
        data={"role_resume_id": str(chosen.candidate.resume.id)} if chosen else {},
    )
    return chosen
