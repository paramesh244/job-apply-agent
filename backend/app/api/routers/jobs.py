"""Jobs the agent found for the user (one application row per job), with scores and filter reasons."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import Select, case, func, or_, select

from app.deps import CurrentUser, SessionDep
from app.models import Application, Event, JDExtraction, Job, JobPosting, SearchProfile
from app.models.enums import ApplicationStatus
from app.schemas.agent import JobDetailOut, JobItem, JobsOut, PostingOut
from app.services.discovery.pipeline import user_skills
from app.services.events import event_to_dict
from app.services.profile.schema import MasterProfileData
from app.services.profile.store import current_profile

router = APIRouter(prefix="/jobs", tags=["jobs"])

StatusFilter = Literal["matched", "skipped", "filtered_out", "discovered", "all"]


def _item(app: Application, job: Job, posting: JobPosting | None, sp_name: str | None) -> JobItem:
    age = None
    if posting and posting.posted_age_min_h is not None:
        age = posting.posted_age_min_h + (datetime.now(UTC) - posting.scraped_at).total_seconds() / 3600
    return JobItem(
        id=app.id,
        status=app.status.value,
        score=app.score,
        title=job.title,
        company=job.company,
        location=job.location,
        work_mode=job.work_mode.value if job.work_mode else None,
        platform=posting.platform.value if posting else "",
        url=posting.source_url if posting else "",
        posted_text=posting.posted_text if posting else None,
        age_hours=round(age, 1) if age is not None else None,
        applicants_text=posting.applicants_text if posting else None,
        applicants_lower=posting.applicants_lower if posting else None,
        applicants_upper=posting.applicants_upper if posting else None,
        filter_reason=app.filter_reason,
        search_profile=sp_name,
        found_at=app.created_at,
    )


def _base(user_id: uuid.UUID) -> Select:
    return (
        select(Application, Job, JobPosting, SearchProfile.name)
        .join(Job, Job.id == Application.job_id)
        .outerjoin(JobPosting, JobPosting.id == Application.posting_id)
        .outerjoin(SearchProfile, SearchProfile.id == Application.search_profile_id)
        .where(Application.user_id == user_id)
    )


@router.get("", response_model=JobsOut)
async def list_jobs(
    user: CurrentUser,
    session: SessionDep,
    status_: Annotated[StatusFilter, Query(alias="status")] = "matched",
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobsOut:
    stmt = _base(user.id)
    if status_ != "all":
        stmt = stmt.where(Application.status == ApplicationStatus(status_))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Job.title.ilike(like), Job.company.ilike(like), Job.location.ilike(like)))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Best matches first; jobs with a confirmed low applicant count before unknown ones at equal score.
    confirmed = case((JobPosting.applicants_upper.is_not(None), 0), else_=1)
    stmt = stmt.order_by(Application.score.desc().nulls_last(), confirmed, Application.created_at.desc())
    rows = (await session.execute(stmt.limit(limit).offset(offset))).all()
    counts = dict(
        (
            await session.execute(
                select(Application.status, func.count())
                .where(Application.user_id == user.id)
                .group_by(Application.status)
            )
        ).all()
    )
    return JobsOut(
        items=[_item(a, j, p, n) for a, j, p, n in rows],
        total=total,
        counts={k.value if hasattr(k, "value") else k: v for k, v in counts.items()},
    )


@router.get("/{application_id}", response_model=JobDetailOut)
async def get_job(application_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> JobDetailOut:
    row = (await session.execute(_base(user.id).where(Application.id == application_id))).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    app, job, posting, sp_name = row
    jd = await session.get(JDExtraction, job.id)
    postings = await session.scalars(select(JobPosting).where(JobPosting.job_id == job.id))
    events = await session.scalars(
        select(Event).where(Event.user_id == user.id, Event.application_id == app.id).order_by(Event.id)
    )
    yours: list[str] = []
    if jd and app.search_profile_id and (sp := await session.get(SearchProfile, app.search_profile_id)):
        prof = await current_profile(session, user.id)
        master = MasterProfileData.model_validate(prof.parsed) if prof else None
        mine = user_skills(master, sp)
        yours = [s for s in [*jd.required_skills, *jd.nice_skills] if s in mine]
    item = _item(app, job, posting, sp_name)
    return JobDetailOut(
        **item.model_dump(),
        description=job.description,
        employment_type=job.employment_type,
        # The platform's own field first, else what the description says ("3 to 5 years").
        experience_min=job.experience_min
        if job.experience_min is not None
        else (jd.min_years if jd else None),
        experience_max=job.experience_max
        if job.experience_min is not None
        else ((jd.data or {}).get("max_years") if jd else None),
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        score_breakdown=app.score_breakdown or {},
        explanation=app.explanation,
        required_skills=list(jd.required_skills) if jd else [],
        nice_skills=list(jd.nice_skills) if jd else [],
        your_skills=yours,
        postings=[
            PostingOut(
                platform=p.platform.value,
                url=p.source_url,
                apply_url=p.apply_url,
                posted_text=p.posted_text,
                applicants_text=p.applicants_text,
                applicants_checked_at=p.applicants_checked_at,
            )
            for p in postings
        ],
        timeline=[event_to_dict(e) for e in events],
    )
